// @vitest-environment happy-dom
import { expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import SimulationTimeline from '../src/components/SimulationTimeline.vue'
import { useProject } from '../src/store'
import { duration, indexTrace } from '../src/timeline'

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
