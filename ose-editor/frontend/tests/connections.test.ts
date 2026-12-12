// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import { VueFlow, type VueFlowStore } from '@vue-flow/core'
import GraphView from '../src/components/GraphView.vue'
import { assessConnection, publishers } from '../src/connections'
import { useProject } from '../src/store'

function project() {
  return { revision: 'r1', model: 'model.json', documents: { 'model.json': { value: {
    version: 2, schemas: 'schemas', components: {
      source: { inputs: { feedback: { root: 'Reading', activates: { message: ['out'] } } }, outputs: { out: { root: 'Reading' } } },
      compute: { inputs: { input: { root: 'Reading', schema: 'consumer', activates: { message: ['out'] } } }, outputs: { out: { root: 'Reading' } } },
      wrong: { inputs: { input: { root: 'Other' } }, outputs: {} },
    }, external_topics: { 'ambient.topic': { root: 'Reading' } },
    subscriptions: [{ id: 'existing', from: 'source.out', to: 'compute.input' }],
  } } }, workspace: { positions: {}, groups: {}, pinned: [] }, validation: null as any }
}
const source = { endpoint: 'source.out', external: false }
function report(compatible = true) {
  return { root: 'Reading', publisher_schema: 'schemas', consumer_schema: 'consumer', compatible,
    code: 'missing_required', path: 'Reading/2', message: 'Required field 2 is missing' }
}

describe('connection guidance', () => {
  it('requires migration before connecting a v1 model', () => {
    const state = project()
    state.documents['model.json'].value.version = 1
    expect(assessConnection(state, source, 'compute.input')).toMatchObject({ status: 'incompatible', message: expect.stringContaining('Migrate') })
  })
  it('rejects missing ports, different roots and direct or transitive cycles', () => {
    const state = project()
    expect(assessConnection(state, source, 'missing.input').status).toBe('incompatible')
    expect(assessConnection(state, source, 'wrong.input').message).toContain('Different logical roots')
    expect(assessConnection(state, source, 'source.feedback').message).toContain('cycle')
    expect(assessConnection(state, { endpoint: 'compute.out', external: false }, 'source.feedback').message).toContain('cycle')
  })
  it('allows fan-in and dotted external topics, with explicit unknown status before validation', () => {
    const state = project(), before = JSON.stringify(state)
    expect(assessConnection(state, source, 'compute.input').status).toBe('unknown')
    expect(assessConnection(state, { endpoint: 'ambient.topic', external: true }, 'compute.input').status).toBe('unknown')
    expect(publishers(state.documents['model.json'].value)).toContainEqual({ endpoint: 'ambient.topic', external: true })
    expect(JSON.stringify(state)).toBe(before)
  })
  it('uses directional, scoped SDL reports only for their validated revision', () => {
    const state = project()
    state.validation = { revision: 'r1', connection_contracts: [report(false)] }
    expect(assessConnection(state, source, 'compute.input')).toMatchObject({ status: 'incompatible', message: expect.stringContaining('Reading/2') })
    state.validation.connection_contracts = [report()]
    expect(assessConnection(state, source, 'compute.input').status).toBe('compatible')
    // The reverse schema direction was not checked.
    state.validation.connection_contracts = [{ ...report(), publisher_schema: 'consumer', consumer_schema: 'schemas' }]
    expect(assessConnection(state, source, 'compute.input').status).toBe('unknown')
    state.validation = { revision: 'old', connection_contracts: [report(false)] }
    expect(assessConnection(state, source, 'compute.input').status).toBe('unknown')
  })
  it('rejects stale model projections and conflicting shared reception', () => {
    const state: any = project()
    state.documents['model.json'].stale = true
    expect(assessConnection(state, source, 'compute.input').message).toContain('Repair the model')
    state.documents['model.json'].stale = false
    state.documents['model.json'].value.subscriptions.push({ id: 'other', from_topic: 'ambient.topic', to: 'compute.input', qos: { buffer: 'latest' } })
    expect(assessConnection(state, source, 'compute.input').message).toContain('conflicting reception')
  })
})

let wrapper: VueWrapper | undefined
afterEach(() => { wrapper?.unmount(); wrapper = undefined; vi.restoreAllMocks(); vi.unstubAllGlobals() })
async function graph(state = project()) {
  const pinia = createPinia(); setActivePinia(pinia)
  vi.stubGlobal('Worker', class { onmessage: any; postMessage() {} terminate() {} })
  const store = useProject(); store.project = state; store.selection = { file: 'model.json', path: [] }
  const command = vi.spyOn(store, 'command').mockResolvedValue({ id: 'preview' })
  wrapper = mount(GraphView, { attachTo: document.body, global: { plugins: [pinia, [PrimeVue, { unstyled: true }]] } })
  await flushPromises()
  return { store, command, flow: wrapper.findComponent(VueFlow) }
}

describe('assisted graph connections', () => {
  it('distinguishes configured activations and opens the handler or callback from the node', async () => {
    const file = 'components/compute/handler.py'
    const model = 'model.json', deployment = 'deployment.json'
    const state = { ...project(), selected_deployment: deployment,
      model_contexts: { [model]: { profiles: { [deployment]: { handlers: { compute: file } } } } } }
    Object.assign(state.documents[model].value.components.compute.inputs, {
      input: { root: 'Reading', timeout: 2 },
      clock: { kind: 'timer', timer: { mode: 'periodic', delay: 0.5 } },
      cached: { mode: 'pull', root: 'Reading' },
    })
    await graph(state)
    const node = wrapper!.get('[data-id="component:compute"]')
    expect(node.get('[data-kind="pull"]').text()).toBe('Pull · passive')
    expect(node.get('[data-kind="timeout"]').text()).toContain('Timeout · 2 s')
    expect(node.get('[data-kind="timer"]').text()).toContain('Timer · Every 0.5 s')
    expect(node.find('[data-handleid="compute.clock"]').exists()).toBe(false)
    await node.get('button[aria-label="Open handler for compute"]').trigger('click')
    await node.get('button[data-kind=callback]').trigger('click')
    await node.get('button[data-kind=timeout]').trigger('click')
    await node.get('button[data-kind=timer]').trigger('click')
    expect(wrapper!.emitted('open-handler')).toEqual([[{ file }], [{ file, callback: 'on_input' }],
      [{ file, callback: 'on_input' }], [{ file, callback: 'on_clock' }]])
  })
  it.each([
    ['source', 'ambient.topic', { from_topic: 'ambient.topic' }],
    ['target', 'source.feedback', { to: 'source.feedback' }],
  ])('previews a mouse drag of the %s end without moving the draft edge', async (end, destination, change) => {
    const { store, command, flow } = await graph()
    store.select('model.json', ['subscriptions', '0'])
    const validation = vi.spyOn(store, 'validate').mockImplementation(async () => {
      store.project.validation = { revision: 'r1', connection_contracts: [report(), { ...report(), consumer_schema: 'schemas' }] }
    })
    // happy-dom does not lay out the graph. Supply measured node and port bounds.
    const graphStore = flow.vm.$.exposed as VueFlowStore
    for (const element of wrapper!.findAll('.vue-flow__node')) {
      const node = graphStore.findNode(element.attributes('data-id'))!
      node.dimensions = { width: 160, height: 100 }
      for (const type of ['source', 'target'] as const) {
        node.handleBounds[type] = element.findAll('.vue-flow__handle.' + type).map(handle => ({
          id: handle.attributes('data-handleid'), nodeId: node.id, type, position: handle.attributes('data-handlepos') as any,
          x: type === 'source' ? 160 : 0, y: 40, width: 8, height: 8,
        }))
      }
    }
    await flushPromises()
    const anchor = wrapper!.get('.vue-flow__edgeupdater-' + end)
    const handle = wrapper!.get(`[data-handleid="${destination}"]`)
    vi.spyOn(document, 'elementFromPoint').mockReturnValue(handle.element)
    await anchor.trigger('mousedown', { button: 0 })
    document.dispatchEvent(new MouseEvent('mousemove', { clientX: 120, clientY: 40 }))
    document.dispatchEvent(new MouseEvent('mouseup', { clientX: 120, clientY: 40 }))
    await flushPromises()

    expect(validation).toHaveBeenCalledOnce()
    expect(command).toHaveBeenCalledExactlyOnceWith({ action: 'move_subscription', subscription: 'existing', ...change })
    expect(store.project.documents['model.json'].value.subscriptions[0]).toMatchObject({ from: 'source.out', to: 'compute.input' })
  })
  it('checks both legs before previewing insertion on the selected link', async () => {
    const { store, command } = await graph()
    const model = store.project.documents['model.json'].value
    model.components.filter = { inputs: { input: { root: 'Reading' } }, outputs: { out: { root: 'Reading' } } }
    store.select('model.json', ['subscriptions', '0'])
    await flushPromises()
    await wrapper!.findAll('button').find(button => button.text() === 'Insert component')!.trigger('click')
    const form = wrapper!.get('form[aria-label="Insert component on subscription"]')
    await form.get('select').setValue('filter')
    expect(form.text()).toContain('source.out → filter.input')
    expect(form.text()).toContain('filter.out → compute.input')
    const validation = vi.spyOn(store, 'validate').mockResolvedValue(undefined)
    await form.trigger('submit')
    expect(validation).toHaveBeenCalledOnce()
    expect(command).not.toHaveBeenCalled()
    store.project.validation = { revision: 'r1', connection_contracts: [report(), { ...report(), consumer_schema: 'schemas' }] }
    await flushPromises()
    expect(form.text()).toContain('Preview insertion')
    await form.trigger('submit')
    expect(command).toHaveBeenCalledWith({ action: 'insert_component', subscription: 'existing',
      component: 'filter', input: 'input', output: 'out', name: 'existing_in' })
  })
  it('lets the user name a new component when neither endpoint can be reused', async () => {
    const { store, command } = await graph()
    store.project.validation = { revision: 'r1', connection_contracts: [report()] }
    store.select('model.json', ['subscriptions', '0'])
    await flushPromises()
    await wrapper!.findAll('button').find(button => button.text() === 'Insert component')!.trigger('click')
    const form = wrapper!.get('form[aria-label="Insert component on subscription"]')
    const name = form.get('label').get('input')
    expect(document.activeElement).toBe(name.element)
    await name.setValue('source')
    expect(form.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await name.setValue('  relay  ')
    expect(form.text()).toContain('source.out → relay.in')
    expect(form.text()).toContain('relay.out → compute.input')
    await form.trigger('submit')
    expect(command).toHaveBeenCalledExactlyOnceWith({ action: 'insert_component', subscription: 'existing',
      name: 'existing_in', component: 'relay', create: true })
  })
  it('marks drag destinations and explains rejected ports without creating commands', async () => {
    const { flow, command, store } = await graph()
    store.project.validation = { revision: 'r1', connection_contracts: [report()] }
    flow.vm.$emit('connectStart', { nodeId: 'component:source', handleId: 'source.out', handleType: 'source' })
    await flushPromises()
    const target = wrapper!.get('[data-id="component:compute"] .node-port.input')
    expect(target.attributes('data-connection-status')).toBe('compatible')
    const wrong = wrapper!.get('[data-id="component:wrong"] .node-port.input')
    expect(wrong.text()).toContain('× Unavailable')
    await wrong.trigger('pointerenter')
    expect(wrapper!.get('.connection-feedback').text()).toContain('Different logical roots')
    const valid = flow.props('isValidConnection')!
    expect(valid({ source: 'component:source', sourceHandle: 'source.out', target: 'component:wrong', targetHandle: 'wrong.input' } as any, {} as any)).toBe(false)
    expect(command).not.toHaveBeenCalled()
    flow.vm.$emit('connectEnd', undefined)
    await flushPromises()
    expect(wrapper!.find('[data-connection-status]').exists()).toBe(false)
  })
  it('supports reverse drags and real endpoints on collapsed groups', async () => {
    const { store, flow } = await graph()
    store.project.workspace.groups = { pair: { members: ['source', 'compute'], collapsed: true } }
    store.project.revision = 'r2'
    await flushPromises()
    flow.vm.$emit('connectStart', { nodeId: 'group:pair', handleId: 'source.feedback', handleType: 'target' })
    await flushPromises()
    expect(wrapper!.get('[data-id="group:pair"] .node-port.output').attributes('data-connection-status')).toBe('unknown')
    expect(wrapper!.get('[data-id="external:ambient.topic"] .node-port.output').attributes('data-connection-status')).toBe('unknown')
  })
  it('creates a preview from native keyboard-accessible controls and keeps existing fan-in', async () => {
    const { command } = await graph()
    await wrapper!.findAll('button').find(button => button.text() === 'Connect ports')!.trigger('click')
    const publisher = wrapper!.get('select[aria-label="Connection publisher"]')
    expect(document.activeElement).toBe(publisher.element)
    await publisher.setValue(JSON.stringify([true, 'ambient.topic']))
    await wrapper!.get('select[aria-label="Connection destination"]').setValue('compute.input')
    expect(wrapper!.get('#connection-assessment').text()).toContain('Contract unchecked')
    await wrapper!.get('input[aria-label="Connection subscription ID"]').setValue('outside')
    await wrapper!.get('form[aria-label="Connect ports"]').trigger('submit')
    expect(command).toHaveBeenCalledWith({ action: 'connect', name: 'outside', from: 'ambient.topic', to: 'compute.input', external: true })
  })
  it('opens the same review path after a valid drag and disables incompatible selections', async () => {
    const { flow, command, store } = await graph()
    flow.vm.$emit('connect', { source: 'component:source', sourceHandle: 'source.out', target: 'component:compute', targetHandle: 'compute.input' })
    await flushPromises()
    expect(document.activeElement).toBe(wrapper!.get('input[aria-label="Connection subscription ID"]').element)
    expect(command).not.toHaveBeenCalled()
    store.project.validation = { revision: 'r1', connection_contracts: [report(false)] }
    await flushPromises()
    await wrapper!.get('input[aria-label="Connection subscription ID"]').setValue('new_link')
    const submit = wrapper!.findAll('button').find(button => button.text() === 'Preview connection')!
    expect(submit.attributes('disabled')).toBeDefined()
    expect(wrapper!.get('#connection-assessment').text()).toContain('Required field 2 is missing')
    await wrapper!.get('form').trigger('submit')
    expect(command).not.toHaveBeenCalled()
  })
})
