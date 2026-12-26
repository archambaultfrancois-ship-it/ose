<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { useProject } from '../store'
import { duration, loadTimeline, type Entry } from '../timeline'

const props = defineProps<{ run: { id: string; revision: string; deployment: string; state: string } }>()
const emit = defineEmits<{ locate: [component: string] }>()
const store = useProject()
const data = shallowRef<Awaited<ReturnType<typeof loadTimeline>>>()
const error = ref('')
const request = new AbortController()
onBeforeUnmount(() => request.abort())
loadTimeline(props.run.id, store.token, request.signal).then(result => {
  data.value = result
  const first = result.instants.find(item => item.tracks.size)
  select(first?.entries.find(event => event.kind === 'tick') ?? first?.entries[0] ?? result.instants[0].entries[0])
}).catch(reason => { if (!request.signal.aborted) error.value = reason.message })

const selected = shallowRef<Entry>()
const marker = shallowRef<Entry>()
const filter = ref('')
const times = computed(() => data.value?.instants ?? [])
const position = ref(0)
const instant = computed(() => times.value[position.value])
const columns = computed(() => {
  const offset = Math.max(0, Math.min(position.value - 3, times.value.length - 7))
  return times.value.slice(offset, offset + 7)
})
const tracks = computed(() => data.value?.components.filter(name => name.toLowerCase().includes(filter.value.toLowerCase())) ?? [])
const path = computed(() => selected.value?.message ? data.value?.linked.get(selected.value.message) ?? [] : [])
const origin = computed(() => selected.value?.message && data.value?.publications.get(selected.value.message))
const consumers = computed(() => path.value.filter(e => e.kind === 'tick' || e.read))
const nextRead = computed(() => consumers.value.find(event => event.line > (selected.value?.line ?? 0)))
const eventsPanel = ref<HTMLElement>()
watch(selected, () => {
  eventsPanel.value?.querySelector<HTMLElement>('[aria-pressed=true]')?.scrollIntoView?.({ block: 'nearest' })
}, { flush: 'post' })
const currentModel = computed(() => props.run.revision === store.project?.saved_revision
  && !store.project.sources_dirty && !Object.keys(store.sourceDrafts).length)
const picked = computed(() => {
  const item = store.selection
  if (!currentModel.value || item?.file !== store.project.model) return ''
  const prefix = store.modelTrail.slice(1).map(step => step.name)
  return item?.path?.[0] === 'components' || item?.path?.[0] === 'subsystems' ? [...prefix, item.path[1]].join('.') : ''
})
const interval = computed(() => {
  if (!marker.value || !selected.value) return
  const start = marker.value.time, end = selected.value.time
  const counts = { ticks: 0, publications: 0 }
  for (const point of times.value) {
    if (point.time < (start < end ? start : end)) continue
    if (point.time > (start > end ? start : end)) break
    for (const event of point.entries) {
      if (event.kind === 'tick') counts.ticks++
      if (event.kind === 'publication') counts.publications++
    }
  }
  return { delta: duration(end - start), ...counts }
})

function select(entry?: Entry) {
  if (!entry || !data.value) return
  selected.value = entry
  position.value = entry.instant
}
function move(index: number) {
  select(times.value[index]?.entries[0])
}
function step(direction: 1 | -1) {
  const wave = (selected.value?.wave ?? 0) + direction
  const target = instant.value.entries.find(e => e.wave === wave)
  if (target) select(target)
  else {
    const next = times.value[position.value + direction]
    select(direction > 0 ? next?.entries[0] : next?.entries.find(e => e.wave === next.waves))
  }
}
function nextActivation(component: string) {
  for (let i = position.value; i < times.value.length; i++) {
    const tick = times.value[i].tracks.get(component)?.find(e => e.kind === 'tick' && e.line > (selected.value?.line ?? 0))
    if (tick) { select(tick); return }
  }
  select(times.value.find(p => p.tracks.has(component))?.tracks.get(component)?.[0])
}
watch(picked, name => {
  if (name && data.value?.components.includes(name) && selected.value?.component !== name) nextActivation(name)
})
</script>

<template>
  <section class="timeline" aria-label="Simulation timeline">
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <p v-else-if="!data || !selected" role="status">Reading simulation trace…</p>
    <template v-else>
      <header>
        <strong>Virtual time · {{ duration(instant.time) }}</strong>
        <button :disabled="selected === times[0].entries[0]" @click="step(-1)">← Previous wave</button>
        <button :disabled="position === times.length - 1 && selected.wave === instant.waves" @click="step(1)">Next wave →</button>
        <button @click="marker = marker ? undefined : selected">{{ marker ? 'Clear A' : 'Set A' }}</button>
        <span v-if="marker && interval">A {{ duration(marker.time) }} → B {{ duration(selected.time) }} · Δ {{ interval.delta }} · {{ interval.ticks }} activations · {{ interval.publications }} publications (inclusive)</span>
        <small>{{ run.deployment }} · {{ run.revision }} · {{ run.state }}</small>
      </header>
      <p v-if="!data.stopped || run.state !== 'finished'" class="error">Incomplete run · only recorded events are shown.</p>
      <p v-if="!data.components.length">No component activity was recorded during this interval.</p>
      <p v-if="!currentModel">The model has changed. Graph navigation is unavailable for this revision.</p>
      <div class="readout">
        <div>
          <input type="range" min="0" :max="times.length - 1" :value="position" aria-label="Event instant"
                 :aria-valuetext="duration(instant.time)" @input="move(Number(($event.target as HTMLInputElement).value))" />
          <div class="lanes">
            <table aria-label="Component activations">
              <thead><tr><th><input v-model="filter" type="search" placeholder="Filter components" aria-label="Filter components" /></th>
                <th v-for="point in columns" :key="String(point.time)">
                  <button :aria-pressed="point === instant" @click="select(point.entries[0])">{{ duration(point.time) }}</button>
                </th>
              </tr></thead>
              <tbody><tr v-for="name in tracks" :key="name" :class="{ focus: name === selected.component || name === picked }">
                <th><button :title="name" @click="nextActivation(name)">{{ name }}</button></th>
                <td v-for="point in columns" :key="String(point.time)" :class="{ cursor: point === instant }">
                  <button v-if="point.tracks.has(name)" :aria-label="name + ' at ' + duration(point.time)"
                          :aria-pressed="point === instant && name === selected.component"
                          @click="select(point.tracks.get(name)?.[0])">● {{ point.tracks.get(name)?.length }}</button>
                </td>
              </tr></tbody>
            </table>
          </div>
          <small>Event instants · dots count component events · select a track name to find its next activation.</small>
        </div>
        <div ref="eventsPanel" class="events">
          <strong>{{ duration(instant.time) }} · {{ instant.waves }} waves</strong>
          <template v-for="(entry, i) of instant.entries" :key="entry.line">
            <b v-if="entry.wave && instant.entries[i-1]?.wave !== entry.wave">Wave {{ entry.wave }}</b>
            <button :aria-pressed="entry === selected" @click="select(entry)">
              {{ entry.component }} {{ entry.label }}
            </button>
          </template>
        </div>
        <aside>
          <strong>Line {{ selected.line }} · {{ selected.label }}</strong>
          <p v-if="selected.component">{{ selected.component }}</p>
          <p v-if="selected.detail">{{ selected.detail }}</p>
          <button v-if="selected.component && currentModel && !['scenario', 'external'].includes(selected.component)"
                  @click="emit('locate', selected.component)">Show {{ selected.component }} in graph</button>
          <template v-if="selected.message">
            <p>Message <code>{{ selected.message }}</code></p>
            <button v-if="origin && origin !== selected" @click="select(origin)">Go to publication</button>
            <button v-if="nextRead" @click="select(nextRead)">Next observed read →</button>
            <p v-if="!origin">Publication unavailable</p>
            <small>Publication, admissions and observed reads · virtual time</small>
            <button v-for="entry in path" :key="entry.line" :aria-pressed="entry === selected" @click="select(entry)">
              {{ duration(entry.time) }} · {{ entry.component }} {{ entry.label }}
            </button>
            <p v-if="!consumers.length">No read observed in this trace.</p>
            <p v-else-if="origin && consumers.includes(selected)">Age at read · {{ duration(selected.time - origin.time) }}</p>
          </template>
          <p v-else-if="selected.kind === 'tick'">Activated by {{ selected.label }}.</p>
        </aside>
      </div>
    </template>
  </section>
</template>

<style scoped>
.timeline { font-size:12px; line-height:1.55; overflow-wrap:anywhere }
header { display:flex; flex-wrap:wrap; align-items:center; gap:6px; margin-bottom:8px }
header small { margin-left:auto }
.readout { display:grid; grid-template-columns:minmax(0, 2fr) minmax(160px, 1fr) minmax(160px, 1fr); gap:10px }
.readout > div, aside { min-width:0 }
.lanes, .events, aside { overflow:auto; max-height:218px; scrollbar-width:thin }
.events, aside { border-left:1px solid #dce4ef; padding:0 8px }
b, .events button, aside button { display:block; text-align:left; width:100%; margin:3px 0 }
b { font-size:11px; color:#5c7190 }
input { width:100%; accent-color:#3159c7 }
input[type=search] { min-width:130px; border:1px solid #dce4ef; border-radius:4px; padding:5px }
table { border-collapse:separate; border-spacing:0; width:100%; white-space:nowrap; font-size:11px }
td, th { text-align:center; border-bottom:1px solid #edf1f6; background:white }
th:first-child { position:sticky; left:0; text-align:left; z-index:1 }
thead th { position:sticky; top:0; z-index:2 }
thead th:first-child { z-index:3 }
.focus th, .cursor { background:#e9f1ff }
button { background:#f3f6fc; color:#274668; padding:4px 7px; border:0; border-radius:4px }
button:hover:enabled { background:#dae6fb }
button[aria-pressed=true] { background:#2447b5; color:white }
button:disabled { opacity:.5 }
tbody th button { max-width:165px; overflow:hidden; text-overflow:ellipsis }
@media(max-width:1300px) { .readout { grid-template-columns:minmax(0,1fr) minmax(0,1fr) } .readout > div:first-child { grid-column:1/-1 } .lanes { max-height:115px } }
</style>
