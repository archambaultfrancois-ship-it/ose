import { parse } from 'lossless-json'

export type WindowBounds = { from_ns: string; until_ns: string }
export type Check = WindowBounds & { topic: string; kind: 'count' | 'silence' | 'read'; limit: string; reader?: string }
export type Scenario = { version: number; duration_ns: string; pause: (WindowBounds & { component: string }) | null; checks: Check[] }
export type TimelineRun = {
  topics?: string[]
  case?: Scenario
  result?: { checks?: { passed: boolean; detail: string; line: number | null }[] }
  id: string; revision: string; deployment: string; state: string; capture?: boolean; duration?: number
}
export type Entry = {
  line: number
  time: bigint
  instant: number
  wave: number
  kind: string
  label: string
  component?: string
  message?: string
  detail?: string
  read?: boolean
  topic?: string
  subscription?: string
  result?: string
  stopReason?: string
  signature: string
}
export type Instant = { time: bigint; entries: Entry[]; tracks: Map<string, Entry[]>; waves: number }

export function duration(ns: bigint) {
  if (ns === 0n) return '0 ms'
  for (const [scale, unit] of [[1000000000n, 's'], [1000000n, 'ms'], [1000n, 'µs']] as const) {
    if (ns % scale === 0n) return ns / scale + ' ' + unit
  }
  return ns + ' ns'
}

// Index by engine identity. Application IDs may be absent or shared by multiple publications.
export function indexTrace(source: string) {
  const instants: Instant[] = []
  const events: Entry[] = []
  const publications = new Map<string, Entry>()
  const linked = new Map<string, Entry[]>()
  const components = new Set<string>()
  let current: Instant | undefined
  let stopped = false
  let waveHeader = ''
  let line = 0
  for (const row of source.split('\n')) {
    line++
    if (!row.trim()) continue
    if (line > 100000) throw Error('Timeline limit: 100,000 lines. Download the trace for offline inspection.')
    try {
      // Preserve exact integer nanoseconds and uint64 application IDs.
      const event = parse(row, undefined, number => number) as Record<string, string> & { inputs: Record<string, string | null>; enabled: boolean }
      const time = BigInt(event.time_ns)
      if (typeof event.event !== 'string' || (current && time < current.time)) throw Error()
      if (!current || current.time !== time) {
        current = { time, entries: [], tracks: new Map(), waves: 0 }
        instants.push(current)
      }
      if (event.event === 'wave') {
        current.waves++
        waveHeader = row + '\n'
        continue
      }
      if (event.event === 'stop') stopped = true
      const entry: Entry = { line, time, instant: instants.length - 1, wave: current.waves, kind: event.event,
        label: event.event, component: event.component, signature: waveHeader + row }
      waveHeader = ''
      switch (event.event) {
        case 'tick': {
          const [port, id] = Object.entries(event.inputs)[0] as [string, string | null]
          entry.label = event.activation_event + ' · ' + port
          entry.message = id ?? undefined
          entry.detail = 'Activation #' + event.tick_index
          break
        }
        case 'publication':
          entry.message = event.id
          entry.topic = event.topic
          entry.label = 'Publish ' + event.topic
          // Component publications are named component:tick:output. External IDs have a different form.
          entry.component = event.id.match(/^(.+):\d+:\d+$/)?.[1]
          if (event.app_id != null) entry.detail = 'Application ID ' + event.app_id
          publications.set(event.id, entry)
          break
        case 'admission':
          entry.message = event.id
          entry.subscription = event.subscription
          entry.result = event.result
          entry.label = event.subscription + ' · ' + event.result
          break
        case 'input_operation':
          entry.label = event.operation + ' · ' + event.port
          entry.message = event.handle
          entry.read = event.operation === 'get' || event.operation === 'pull'
          break
        case 'component_state':
          entry.label = event.enabled ? 'Enabled' : 'Disabled'
          break
        case 'parameter':
        case 'parameter_initial':
          entry.label += ' · ' + event.path
          break
        case 'stop':
          entry.stopReason = event.reason
          entry.label += ' · ' + event.reason
          break
      }
      if (event.microstep != null) entry.detail = [entry.detail, 'Microstep ' + event.microstep].filter(Boolean).join(' · ')
      events.push(entry)
      current.entries.push(entry)
      if (entry.component) {
        components.add(entry.component)
        const track = current.tracks.get(entry.component) ?? []
        track.push(entry)
        current.tracks.set(entry.component, track)
      }
      if (entry.message) {
        const path = linked.get(entry.message) ?? []
        path.push(entry)
        linked.set(entry.message, path)
      }
    } catch {
      throw Error('Invalid simulation trace at line ' + line)
    }
  }
  if (!instants.length || instants.some(point => !point.entries.length)) throw Error('The simulation trace is empty.')
  return { instants, events, publications, linked, components: [...components].sort(), stopped }
}

export async function loadTimeline(id: string, token: string, signal: AbortSignal) {
  const response = await fetch('/api/v1/simulation/' + encodeURIComponent(id) + '/trace', {
    headers: { Authorization: 'Bearer ' + token }, signal,
  })
  if (!response.ok || !response.body) throw Error('Could not load this simulation trace.')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let size = 0, source = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    size += value.byteLength
    if (size > 16 * 1024 * 1024) {
      await reader.cancel()
      throw Error('Timeline limit: 16 MiB. Download the trace for offline inspection.')
    }
    source += decoder.decode(value, { stream: true })
  }
  return indexTrace(source + decoder.decode())
}

export type Timeline = ReturnType<typeof indexTrace>

// The simulator writes canonical rows. Include payload hashes, admission results,
// logical order and exact timestamps, even when the displayed labels are equal.
export function firstDifference(reference: Timeline, current: Timeline) {
  const size = Math.max(reference.events.length, current.events.length)
  for (let i = 0; i < size; i++) {
    const before = reference.events[i], after = current.events[i]
    if (before?.signature !== after?.signature) return { before, after }
  }
}

export function samePublication(reference: Timeline, event: Entry, offset = 0n) {
  if (!event.topic) return
  const point = reference.instants.find(item => item.time === event.time - offset)
  const matches = point?.entries.filter(other => other.topic === event.topic)
  return matches?.length === 1 ? matches[0] : undefined
}

// Count recorded decisions, never infer queue depths or evictions from later silence.
export function admissions(trace: Timeline) {
  const totals = new Map<string, number>()
  for (const event of trace.events) {
    if (event.kind !== 'admission') continue
    const name = event.subscription + ' · ' + event.result
    totals.set(name, (totals.get(name) ?? 0) + 1)
  }
  return totals
}

// Use the first publication on a user-chosen topic as a shared time origin.
// A burst at that instant has a well-defined time even if its messages have no unique pairing.
export function publicationAnchors(reference: Timeline, current: Timeline) {
  function first(trace: Timeline) {
    const topics = new Map<string, Entry>()
    for (const event of trace.publications.values()) {
      if (event.topic && !topics.has(event.topic)) topics.set(event.topic, event)
    }
    return topics
  }
  const old = first(reference)
  const anchors = new Map<string, { event: Entry; delta: bigint }>()
  for (const [topic, event] of first(current)) {
    const prior = old.get(topic)
    if (prior) anchors.set(topic, { event, delta: event.time - prior.time })
  }
  return anchors
}
