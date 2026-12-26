// @vitest-environment happy-dom
import { expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import SimulationPanel from '../src/components/SimulationPanel.vue'
import { useProject } from '../src/store'

it('runs the saved local deployment with the chosen duration and can stop it', async () => {
  const pinia = createPinia(); setActivePinia(pinia)
  const store = useProject()
  store.project = {
    model: 'model.json', revision: 'current', saved_revision: 'saved', sources_dirty: true,
    deployments: ['local.json', 'cluster.json'], documents: {
      'local.json': { value: { execution: 'local' } },
      'cluster.json': { value: { execution: 'distributed' } },
    },
  }
  const running = { id: 'run-id', state: 'running', revision: 'saved', deployment: 'local.json', log: 'Tick 1' }
  const api = vi.spyOn(store, 'api').mockResolvedValueOnce(null)
    .mockResolvedValueOnce(running)
    .mockResolvedValueOnce({ ...running, state: 'stopped', trace: true })
  const wrapper = mount(SimulationPanel, {
    props: { deployment: 'cluster.json' }, global: { plugins: [pinia, [PrimeVue, { unstyled: true }]] },
  })
  try {
    await flushPromises()
    expect(wrapper.findAll('option').map(option => option.text())).toEqual(['local.json'])
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    store.project = { ...store.project, sources_dirty: false }
    await wrapper.get('input[aria-label="Simulation duration"]').setValue('2.5')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api).toHaveBeenLastCalledWith('simulation', {
      revision: 'current', deployment: 'local.json', duration: 2.5,
    })
    expect(wrapper.get('[aria-label="Simulation log"]').text()).toContain('Tick 1')
    await wrapper.get('button[aria-label="Stop"]').trigger('click')
    await flushPromises()
    expect(api).toHaveBeenLastCalledWith('simulation/run-id', undefined, 'DELETE')
    expect(wrapper.get('button[aria-label="Download trace"]').exists()).toBe(true)
    await wrapper.get('button[aria-label="Open timeline"]').trigger('click')
    expect(wrapper.emitted('timeline')?.[0][0]).toMatchObject({ id: 'run-id', state: 'stopped' })
  } finally { wrapper.unmount() }
})

it('keeps a run available on reopening and polls until its final result', async () => {
  vi.useFakeTimers()
  const pinia = createPinia(); setActivePinia(pinia)
  const store = useProject()
  store.project = {
    model: 'model.json', revision: 'draft', saved_revision: 'saved', sources_dirty: false,
    deployments: ['local.json'], documents: { 'local.json': { value: {} } },
  }
  const running = { id: 'existing', state: 'running', revision: 'saved', deployment: 'local.json', log: 'Tick 1' }
  const api = vi.spyOn(store, 'api').mockResolvedValue(running)
  const open = () => mount(SimulationPanel, {
    global: { plugins: [pinia, [PrimeVue, { unstyled: true }]] },
  })
  let wrapper = open()
  try {
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('running')
    wrapper.unmount()
    await vi.advanceTimersByTimeAsync(800)
    expect(api).toHaveBeenCalledTimes(1)
    wrapper = open()
    await flushPromises()
    expect(wrapper.get('[aria-label="Simulation log"]').text()).toBe('Tick 1')
    api.mockResolvedValue({ ...running, state: 'finished', trace: true,
      result: { time_ns: '3000000000', ticks: 6, publications: 6, stop_reason: 'duration' } })
    await vi.advanceTimersByTimeAsync(400)
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('finished')
    expect(wrapper.text()).toContain('3 simulated seconds · 6 ticks · 6 publications')
    expect(wrapper.get('button[aria-label="Download trace"]').exists()).toBe(true)
    await vi.advanceTimersByTimeAsync(800)
    expect(api.mock.calls).toEqual([['simulation'], ['simulation'], ['simulation']])
  } finally { wrapper.unmount(); vi.useRealTimers() }
})
