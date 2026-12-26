// @vitest-environment happy-dom
import { expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import TimelineCase from '../src/components/TimelineCase.vue'
import SimulationTimeline from '../src/components/SimulationTimeline.vue'
import { useProject } from '../src/store'
import { admissions, duration, firstDifference, indexTrace, publicationAnchors, samePublication } from '../src/timeline'

const events = [
  { event: 'start' },
  { event: 'wave', components: ['producer'] },
  { event: 'tick', component: 'producer', inputs: { clock: null }, activation_event: 'timeout', tick_index: 1 },
  { event: 'publication', topic: 'producer.out', id: 'producer:1:1', app_id: 0 },
  { event: 'admission', id: 'producer:1:1', subscription: 'ticks', result: 'accepted' },
  { event: 'admission', id: 'producer:1:1', subscription: 'other', result: 'disabled' },
  { event: 'wave', components: ['receiver'] },
  { event: 'tick', component: 'receiver', inputs: { input: 'producer:1:1' }, activation_event: 'message', tick_index: 1 },
  { event: 'wave', components: ['monitor'], time_ns: 3000000 },
  { event: 'tick', component: 'monitor', inputs: { clock: null }, activation_event: 'timeout', tick_index: 1, time_ns: 3000000 },
  { event: 'input_operation', operation: 'pull', component: 'monitor', port: 'last', handle: 'producer:1:1', time_ns: 3000000 },
  { event: 'stop', time_ns: 4000000, reason: 'duration' },
]
const trace = events.map(event => JSON.stringify({ time_ns: 1000000, ...event })).join('\n')

it('keeps waves, fan-out and later Pull operations linked by publication identity', () => {
  const data = indexTrace(trace)
  expect(data.instants[0].waves).toBe(2)
  expect(data.linked.get('producer:1:1')?.map(item => item.kind))
    .toEqual(['publication', 'admission', 'admission', 'tick', 'input_operation'])
  expect(data.publications.get('producer:1:1')?.detail).toContain('ID 0')
  expect(duration(2000000n)).toBe('2 ms')
  expect(indexTrace('{"event":"start","time_ns":9007199254740993}').instants[0].time).toBe(9007199254740993n)
  expect(() => indexTrace(trace + '\n{')).toThrow('line 13')
  expect(() => indexTrace('')).toThrow('empty')
})

it('steps through a timestamp, follows a message, measures its age and guards graph navigation', async () => {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useProject()
  store.project = { model: 'model.json', saved_revision: 'r1', workspace: {}, documents: {} }
  store.token = 'test'
  vi.stubGlobal('fetch', vi.fn(async () => new Response(trace)))
  const wrapper = mount(SimulationTimeline, {
    props: { run: { id: 'abc', deployment: 'local', revision: 'r1', state: 'finished' } },
    global: { plugins: [pinia] },
  })
  const click = async (label: string) => {
    const button = wrapper.findAll('button').find(item => item.text().includes(label))
    expect(button, wrapper.text()).toBeDefined()
    await button!.trigger('click')
  }
  try {
    await flushPromises()
    expect(fetch).toHaveBeenCalledWith('/api/v1/simulation/abc/trace', expect.objectContaining({
      headers: { Authorization: 'Bearer test' },
    }))
    await click('Next wave')
    expect(wrapper.text()).toContain('Age at read · 0 ms')
    await click('Go to publication')
    await click('Set A')
    await click('monitor pull')
    expect(wrapper.text()).toContain('Age at read · 2 ms')
    expect(wrapper.text()).toContain('3 activations')
    await click('Show monitor in graph')
    expect(wrapper.emitted('locate')).toEqual([['monitor']])
    store.project = { ...store.project, saved_revision: 'r2' }
    await flushPromises()
    expect(wrapper.text()).toContain('Graph navigation is unavailable')
    expect(wrapper.text()).not.toContain('Show monitor in graph')
  } finally { wrapper.unmount(); vi.unstubAllGlobals() }
})

it('locates the first logical change including fingerprints and unequal lengths', () => {
  const data = indexTrace(trace)
  expect(firstDifference(data, indexTrace(trace))).toBeUndefined()
  const changed = indexTrace(trace.replace('"app_id":0', '"app_id":0,"sha256":"changed"'))
  expect(firstDifference(data, changed)?.after?.line).toBe(4)
  expect(firstDifference(data, indexTrace(trace.replace('["producer"]', '["other"]')))?.after?.kind).toBe('tick')
  const shorter = indexTrace(trace.split('\n').slice(0, -1).join('\n'))
  expect(firstDifference(data, shorter)?.after).toBeUndefined()
  expect(firstDifference(data, shorter)?.before?.kind).toBe('stop')
  const replaced = indexTrace(trace.replace('"accepted"', '"full"'))
  expect(admissions(replaced).get('ticks · full')).toBe(1)
  expect(admissions(data).get('ticks · accepted')).toBe(1)
})

it('compares only a unique publication on the same topic and virtual timestamp', () => {
  const data = indexTrace(trace)
  const publication = data.events.find(event => event.kind === 'publication')!
  expect(samePublication(data, publication)).toBe(publication)
  const shifted = indexTrace(trace.replaceAll('"time_ns":1000000', '"time_ns":1500000'))
  const anchor = publicationAnchors(data, shifted).get('producer.out')!
  expect(anchor.delta).toBe(500000n)
  expect(samePublication(data, anchor.event, anchor.delta)).toBe(publication)
  expect(samePublication(data, { ...publication, time: 7n })).toBeUndefined()
  const rows = trace.split('\n')
  rows.splice(4, 0, rows[3].replace('producer:1:1', 'producer:1:2'))
  expect(samePublication(indexTrace(rows.join('\n')), publication)).toBeUndefined()
})

it('opens a reference, jumps to divergence and compares captured fields on demand', async () => {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useProject()
  store.project = { model: 'model.json', saved_revision: 'r1', workspace: {}, documents: {} }
  const run = { id: 'current', deployment: 'local', revision: 'r1', state: 'finished', capture: true }
  const reference = { ...run, id: 'previous', revision: 'r0' }
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const old = url.includes('/previous/')
    if (url.endsWith('/trace')) return new Response(old ? trace.replace('"app_id":0', '"app_id":1') : trace)
    return Response.json({ status: 'matched', message: { type: 'Reading', fields: { header: { type: 'Header', fields: { id: 8 } }, samples: [old ? 40 : 42] } } })
  }))
  const wrapper = mount(SimulationTimeline, { props: { run, reference }, global: { plugins: [pinia] } })
  async function press(label: string) {
    await wrapper.findAll('button').find(button => button.text().includes(label))!.trigger('click')
    await flushPromises()
  }
  try {
    await flushPromises()
    expect(wrapper.text()).toContain('Different saved revisions')
    expect(fetch).toHaveBeenCalledTimes(2)
    await press('Go to first difference')
    await press('Inspect recorded values')
    expect(fetch).toHaveBeenCalledTimes(4)
    expect(wrapper.get('tr.changed').text()).toContain('samples[0]')
    await press('header.id')
    expect(wrapper.get('.values button[aria-pressed=true]').text()).toBe('header.id')
    await wrapper.setProps({ reference: undefined })
    await flushPromises()
    expect(wrapper.text()).not.toContain('First divergence')
  } finally { wrapper.unmount(); vi.unstubAllGlobals() }
})

it('restarts a scenario with a half-open marker range and the saved deployment', async () => {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useProject()
  store.project = { revision: 'r1', model: 'model.json', workspace: {}, documents: {} }
  const api = vi.spyOn(store, 'api').mockResolvedValue({ id: 'variant' })
  const data = indexTrace(trace)
  const run = { id: 'baseline', revision: 'r1', deployment: 'cpu.json', duration: 0.004, state: 'finished' }
  const wrapper = mount(TimelineCase, { props: {
    run, data, selected: data.events.find(event => event.kind === 'publication')!,
    marker: data.instants[1].entries[0], clean: true,
  }, global: { plugins: [pinia] } })
  const press = async (label: string) => {
    const button = wrapper.findAll('button').find(item => item.text().includes(label))!
    await button.trigger('click')
  }
  try {
    await press('Create test')
    expect(wrapper.text()).toContain('1 publications on producer.out')
    await press('Use observed count')
    await press('Add check')
    await press('Suspend A')
    await wrapper.setProps({ clean: false })
    expect(wrapper.findAll('button').find(item => item.text() === 'Run from start')!.attributes('disabled')).toBeDefined()
    await wrapper.setProps({ clean: true })
    await press('Run from start')
    await flushPromises()
    expect(api).toHaveBeenCalledWith('simulation', expect.objectContaining({
      revision: 'r1', deployment: 'cpu.json', duration: 0.004,
      case: { version: 1, duration_ns: '4000000',
        pause: { component: 'producer', from_ns: '1000000', until_ns: '3000000' },
        checks: [{ kind: 'count', topic: 'producer.out', limit: '1', from_ns: '1000000', until_ns: '3000000' }] },
    }))
    expect(wrapper.emitted('started')).toHaveLength(1)
  } finally { wrapper.unmount() }
})
