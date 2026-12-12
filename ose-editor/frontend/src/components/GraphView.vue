<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { VueFlow, useVueFlow, useNodesInitialized, isNode, isEdge, type Elements, type Connection, type EdgeMouseEvent, type EdgeUpdateEvent } from '@vue-flow/core'
import { Background } from '@vue-flow/background'
import { Controls } from '@vue-flow/controls'
import { MiniMap } from '@vue-flow/minimap'
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import ComponentNode from './ComponentNode.vue'
import ComponentEditor from './ComponentEditor.vue'
import DraftChanges from './DraftChanges.vue'
import InsertComponent from './InsertComponent.vue'
import SubsystemTools from './SubsystemTools.vue'
import { graphModel, tracePort, type PortDirection, type PortStep } from '../subsystems'
import { useProject } from '../store'
import { topology, downstream, type LinkStyle } from '../graph'
import { draftTopology, type DraftChange } from '../draft-changes'
import { layoutGraph } from '../layout'
import { assessConnection, inputs, publishers, statusLabel, type Publisher } from '../connections'
const props = defineProps<{ navigationRequest?: number }>()
defineEmits<{ simulate: [] }>()
const store = useProject(), nodes = ref<any[]>([]), edges = ref<any[]>([]), search = ref(''), labels = ref(true), scope = ref('all'), layoutBusy = ref(false)
const elements = computed<Elements>({
  get: () => [...nodes.value, ...edges.value],
  set: value => { nodes.value = value.filter(isNode); edges.value = value.filter(isEdge) },
})
const linkStyle = ref<LinkStyle>('default')
const showActivations = ref(false)
const showDraftChanges = ref(false), savedGraph = ref<any>(), draftChange = ref<DraftChange | null>(null)
const draftStatus = ref('')
const linkStyles = [{ label: 'Curved', value: 'default' }, { label: 'Straight', value: 'straight' }, { label: 'Right-angle', value: 'smoothstep' }]
const model = computed(() => graphModel(store.project))
watch(() => [showDraftChanges.value, store.project?.model, store.project?.revision, store.project?.selected_deployment] as const,
  async ([enabled, key, revision, deployment], _, onCleanup) => {
    savedGraph.value = undefined
    draftChange.value = null
    draftStatus.value = ''
    if (!enabled || !key) return
    if (store.project.documents[key]?.stale || Object.values(model.value?.components || {}).some((node: any) => node._subsystem?.unresolved)) {
      draftStatus.value = 'Repair the model or subsystem definitions to compare the graph.'
      return
    }
    let active = true
    onCleanup(() => { active = false })
    draftStatus.value = 'Loading saved graph…'
    try {
      const query = new URLSearchParams({ model: key, revision })
      if (deployment) query.set('deployment', deployment)
      const saved = await store.api('graph-baseline?' + query)
      if (!active) return
      savedGraph.value = graphModel({ ...store.project, documents: { [key]: { value: saved.model } },
        subsystems: { [key]: saved.subsystems } })
      draftStatus.value = ''
    } catch (error) {
      if (active) draftStatus.value = (error as Error).message
    }
  })
const selectedSubscription = computed(() => store.selection?.path?.[0] === 'subscriptions' && store.selection.file === store.project.model
  ? model.value?.subscriptions?.[Number(store.selection.path[1])] : null)
const publicPort = ref<{ endpoint: string; direction: PortDirection } | null>(null)
watch(() => store.selection, () => { publicPort.value = null }, { flush: 'sync' })
const paths = computed(() => {
  const route = (label: string, endpoint: string, direction: PortDirection, external = false) => ({
    label, endpoint, direction, external, steps: external ? [] : tracePort(store.project, endpoint, direction),
  })
  if (publicPort.value) {
    const { endpoint, direction } = publicPort.value
    return [route(direction === 'inputs' ? 'Public input' : 'Public output', endpoint, direction)]
  }
  const sub = selectedSubscription.value
  if (!sub) return []
  const source = route('Source', sub.from_topic ?? sub.from, 'outputs', 'from_topic' in sub)
  const destination = route('Destination', sub.to, 'inputs')
  return [source, destination].some(path => path.steps[0]?.kind === 'subsystem') ? [source, destination] : []
})
const drag = ref<{ endpoint: string; type: string; external: boolean } | null>(null)
const moving = ref<{ id: string; model: string; revision: string } | null>(null)
const connectionFeedback = ref(''), assistant = ref(false), sourceKey = ref(''), target = ref(''), subscriptionId = ref('')
const sourceSelect = ref<HTMLSelectElement>(), idInput = ref<HTMLInputElement>()
const connectButton = ref<{ $el: HTMLButtonElement }>()
const sourceOptions = computed(() => publishers(model.value).map(source => ({ ...source, key: JSON.stringify([source.external, source.endpoint]) })))
const chosenSource = computed(() => sourceOptions.value.find(source => source.key === sourceKey.value))
const targetOptions = computed(() => inputs(model.value).map(endpoint => ({ endpoint,
  assessment: chosenSource.value ? assessConnection(store.project, chosenSource.value, endpoint) : null })))
const assessment = computed(() => chosenSource.value && target.value ? assessConnection(store.project, chosenSource.value, target.value) : null)
// Configure key filters through the store: Vue Flow's prop validator only
// accepts booleans even though its selection engine supports key arrays.
const { fitView, getViewport, setViewport, getSelectedNodes, selectionKeyCode } = useVueFlow()
selectionKeyCode.value = ['Shift', 'Control', 'Meta']
let overviewViewport: ReturnType<typeof getViewport> | null = null
watch(() => store.editingComponent, async (name, previous) => {
  if (name && !previous) overviewViewport = getViewport()
  else if (!name && previous && overviewViewport) {
    await nextTick()
    await setViewport(overviewViewport)
  }
})
const selectedGroups = computed(() => getSelectedNodes.value.filter(node => node.data.kind === 'group').map(node => node.data.name))
const hasGroups = computed(() => Object.keys(store.project?.workspace.groups || {}).length > 0)
const hasExpandedGroups = computed(() => Object.values(store.project?.workspace.groups || {}).some((group: any) => !group.collapsed))
const selectedComponents = computed(() => getSelectedNodes.value.filter(node => node.data.kind === 'component').map(node => node.data.name))
// Inspector focus is a single object; Vue Flow owns the graph's multiple selection.
let graphInspection: typeof store.selection = null
const worker = new Worker(new URL('../layout.worker.ts', import.meta.url), { type: 'module' })
watch(() => store.project?.revision, () => { connectionFeedback.value = '' })
watch(() => [store.project?.model, store.project?.revision, store.project?.validation, labels.value, search.value, scope.value, linkStyle.value, showActivations.value, store.selection, drag.value, store.busy, store.pending, showDraftChanges.value, savedGraph.value], () => {
  const graph = showDraftChanges.value && savedGraph.value
    ? draftTopology(model.value, savedGraph.value, store.project.workspace, labels.value, linkStyle.value, showActivations.value)
    : topology(model.value, store.project?.workspace, labels.value, linkStyle.value, showActivations.value)
  const inspectionChanged = store.selection !== graphInspection
  const selectedIds = new Set(getSelectedNodes.value.map(node => node.id))
  const chosen = ['components', 'subsystems'].includes(store.selection?.path?.[0] || '') ? store.selection?.path?.[1] || '' : ''
  const inspectedId = chosen ? (model.value?.components[chosen]?._subsystem ? 'subsystem:' : 'component:') + chosen : store.selection?.path?.[0] === 'external_topics' ? 'external:' + store.selection.path[1] : ''
  const highlighted = chosen && scope.value !== 'all' ? downstream(model.value, chosen, scope.value) : null
  graph.nodes.forEach(node => {
    node.data.review = showDraftChanges.value
    node.class = search.value && !node.data.name.toLowerCase().includes(search.value.toLowerCase()) || highlighted && !highlighted.has(node.data.name) ? 'dimmed' : ''
    node.selected = inspectionChanged ? node.id === inspectedId || !!chosen && !!node.data.members?.includes(chosen) : selectedIds.has(node.id)
  })
  if (drag.value) for (const node of graph.nodes) {
    for (const port of node.data.inputs) if (drag.value.type === 'source') {
      port.assistance = assessConnection(store.project, drag.value, port.endpoint, moving.value?.id)
    }
    for (const port of node.data.outputs) if (drag.value.type === 'target') {
      port.assistance = assessConnection(store.project, { endpoint: port.endpoint, external: node.data.kind === 'external' }, drag.value.endpoint, moving.value?.id)
    }
  }
  graph.edges.forEach((edge: any) => {
    edge.selected = selectedSubscription.value?.id === edge.id
    edge.updatable = !showDraftChanges.value && edge.selected && model.value?.version === 2 && !store.busy && !store.pending
  })
  if (showDraftChanges.value && savedGraph.value && !draftStatus.value &&
    !graph.nodes.some(node => node.data.change) && !graph.edges.some((edge: any) => edge.data.change)) {
    draftStatus.value = 'No changes on this graph.'
  }
  nodes.value = graph.nodes; edges.value = graph.edges
  graphInspection = store.selection
}, { immediate: true, deep: false })
const nodesInitialized = useNodesInitialized()
let pendingNavigation = false
async function revealNavigation() {
  if (!pendingNavigation || !nodesInitialized.value || store.editingComponent) return
  await nextTick()
  const path = store.selection?.path || []
  let ids: string[] = []
  if (['components', 'subsystems'].includes(path[0])) {
    const node = nodes.value.find(node => node.id === 'component:' + path[1] || node.id === 'subsystem:' + path[1] || node.data.members?.includes(path[1]))
    if (node) ids = [node.id]
  } else if (path[0] === 'subscriptions') {
    const edge = edges.value.find(edge => edge.id === selectedSubscription.value?.id)
    if (edge) ids = [edge.source, edge.target]
  } else if (path[0] === 'external_topics') ids = ['external:' + path[1]]
  pendingNavigation = false
  if (ids.length) { search.value = ''; await nextTick(); fitView({ nodes: ids, padding: 0.35, maxZoom: 1 }) }
}
watch(() => props.navigationRequest, request => { pendingNavigation = !!request; revealNavigation() }, { immediate: true })
function inspectPublicPort(endpoint: string, direction: PortDirection) {
  store.select(store.project.model, ['subsystems', endpoint.split('.')[0]])
  publicPort.value = { endpoint, direction }
}
function openPortStep(steps: PortStep[], index: number, direction: PortDirection) {
  for (const boundary of steps.slice(0, index)) store.openSubsystem(boundary.owner)
  const step = steps[index]
  if (step.kind === 'component') {
    store.editComponent(step.owner)
    store.select(store.project.model, ['components', step.owner, direction, step.port])
  } else {
    inspectPublicPort(step.endpoint, direction)
    pendingNavigation = true
    void revealNavigation()
  }
}
async function layout() {
  layoutBusy.value = true
  const graph = layoutGraph(nodes.value, edges.value)
  worker.onmessage = async event => {
    layoutBusy.value = false
    if (event.data.error) { store.error = event.data.error; return }
    const positions = { ...store.project.workspace.positions }
    event.data.graph.children.forEach((node: any) => { const name = node.id.startsWith('component:') ? node.id.slice(10) : node.id; if (!store.project.workspace.pinned.includes(name)) positions[name] = { x: node.x, y: node.y } })
    await store.command({ action: 'workspace', positions }, false)
    setTimeout(() => fitView({ padding: 0.15 }), 100)
  }
  worker.postMessage({ id: Date.now(), graph })
}
function validConnection(connection: Connection) {
  // Vue Flow also validates supplied edges. Review edges can reference saved ports.
  if (showDraftChanges.value && 'id' in connection) return true
  return !showDraftChanges.value && !!connection.sourceHandle && !!connection.targetHandle && assessConnection(store.project,
    { endpoint: connection.sourceHandle, external: connection.source.startsWith('external:') },
    connection.targetHandle, moving.value?.id).status !== 'incompatible'
}
function startConnection(event: any) {
  if (!event.handleId || !event.nodeId || !event.handleType) return
  drag.value = { endpoint: event.handleId, type: event.handleType, external: event.nodeId.startsWith('external:') }
  connectionFeedback.value = 'Choose a port: ✓ compatible · ? contract unchecked · × unavailable. Hover a port for details.'
}
function endConnection() {
  drag.value = null
  moving.value = null
}
function startMove({ edge }: EdgeMouseEvent) {
  moving.value = { id: edge.id, model: store.project.model, revision: store.project.revision }
}
async function previewMove({ edge, connection }: EdgeUpdateEvent) {
  const move = moving.value
  if (!move || move.id !== edge.id || move.model !== store.project.model || move.revision !== store.project.revision
    || store.pending || store.busy || !connection.sourceHandle || !connection.targetHandle) return
  const subscription = selectedSubscription.value
  if (subscription?.id !== move.id) return
  const source = { endpoint: connection.sourceHandle, external: connection.source.startsWith('external:') }
  const sourceField = source.external ? 'from_topic' : 'from'
  const target = connection.targetHandle
  const sourceChanged = subscription[sourceField] !== source.endpoint
  const targetChanged = subscription.to !== target
  if (sourceChanged === targetChanged) return
  let result = assessConnection(store.project, source, target, edge.id)
  if (result.status === 'unknown') {
    connectionFeedback.value = 'Checking the SDL contract…'
    await store.validate()
    if (move.model !== store.project.model || move.revision !== store.project.revision
      || store.pending || store.busy || selectedSubscription.value?.id !== move.id) return
    result = assessConnection(store.project, source, target, edge.id)
  }
  connectionFeedback.value = result.message
  if (result.status === 'compatible') {
    await store.command({ action: 'move_subscription', subscription: edge.id,
      ...(targetChanged ? { to: target } : { [sourceField]: source.endpoint }) })
  }
}
async function closeAssistant() {
  assistant.value = false
  await nextTick()
  connectButton.value?.$el.focus()
}
async function openAssistant(source?: Publisher, destination = '') {
  assistant.value = true
  connectionFeedback.value = ''
  sourceKey.value = source ? JSON.stringify([source.external, source.endpoint]) : sourceOptions.value[0]?.key || ''
  target.value = destination
  subscriptionId.value = ''
  await nextTick()
  if (destination) idInput.value?.focus()
  else sourceSelect.value?.focus()
}
function connect(connection: any) {
  const source = { endpoint: connection.sourceHandle, external: connection.source.startsWith('external:') }
  const result = assessConnection(store.project, source, connection.targetHandle)
  if (result.status === 'incompatible') { connectionFeedback.value = result.message; return }
  openAssistant(source, connection.targetHandle)
}
async function previewConnection() {
  if (store.pending || store.busy || !chosenSource.value || !target.value || !subscriptionId.value.trim() || assessment.value?.status === 'incompatible') return
  const prepared = await store.command({ action: 'connect', name: subscriptionId.value.trim(),
    from: chosenSource.value.endpoint, to: target.value, external: chosenSource.value.external })
  if (prepared) assistant.value = false
}
function selected(event: any) {
  const data = event.node.data
  if (showDraftChanges.value) { draftChange.value = data.change || null; return }
  if (data.kind === 'group') return
  store.select(store.project.model, data.kind === 'external' ? ['external_topics', data.name] : data.kind === 'subsystem' ? ['subsystems', data.name] : ['components', data.name])
  graphInspection = store.selection
}
function selectEdge(event: any) {
  if (showDraftChanges.value) draftChange.value = event.edge.data.change || null
  else store.select(store.project.model, ['subscriptions', String(event.edge.data.index)])
}
function inspectInput(component: string, port: string) {
  store.select(store.project.model, ['components', component, 'inputs', port])
  graphInspection = store.selection
}
function expand(event: any) {
  if (showDraftChanges.value) return
  if (event.node.data.kind === 'subsystem') { store.openSubsystem(event.node.data.name); return }
  if (event.node.data.kind === 'component') { store.editComponent(event.node.data.name); return }
  if (event.node.data.kind !== 'group') return
  const groups = JSON.parse(JSON.stringify(store.project.workspace.groups))
  groups[event.node.data.name].collapsed = false
  store.command({ action: 'workspace', groups })
}
function toggleGroups() {
  const groups = JSON.parse(JSON.stringify(store.project.workspace.groups))
  const collapsed = hasExpandedGroups.value
  Object.values(groups).forEach((group: any) => { group.collapsed = collapsed })
  store.command({ action: 'workspace', groups })
}
function position(event: any) { const positions = { ...store.project.workspace.positions }; const node = event.node; positions[node.data.kind === 'component' ? node.data.name : node.id] = node.position; store.command({ action: 'workspace', positions }, false) }
function group() {
  const members = selectedComponents.value, children = selectedGroups.value
  if (!members.length && !children.length) { store.error = 'Select components or groups before creating a visual group.'; return }
  const name = window.prompt('Visual group name')?.trim()
  if (!name) return
  const groups = JSON.parse(JSON.stringify(store.project.workspace.groups))
  if (Object.hasOwn(groups, name)) { store.error = 'A visual group with this name already exists.'; return }
  // Move the selected items into their new parent instead of leaving overlaps.
  Object.values(groups).forEach((group: any) => {
    group.members = (group.members || []).filter((member: string) => !members.includes(member))
    if (group.groups) group.groups = group.groups.filter((child: string) => !children.includes(child))
  })
  store.command({ action: 'workspace', groups: {
    ...groups, [name]: { members, ...(children.length ? { groups: children } : {}), collapsed: true },
  } })
}
onBeforeUnmount(() => worker.terminate())
</script>
<template>
  <div class="graph-workspace">
    <ComponentEditor v-if="store.editingComponent" />
    <div v-show="!store.editingComponent" class="graph-overview">
    <nav v-if="store.modelTrail.length" class="subsystem-breadcrumbs" aria-label="Subsystem hierarchy"><button v-for="(item, index) in store.modelTrail" :key="index" @click="store.parentModel(index)">{{ index ? ' / ' : '' }}{{ item.name }}</button></nav>
    <p v-if="store.project.model !== store.project.root_model" class="definition-notice">Editing shared definition: {{ store.project.model }}. Changes affect every instance of this definition.</p>
    <SubsystemTools v-if="!showDraftChanges" :selected="selectedComponents" />
    <div class="graph-toolbar">
      <InputText v-model="search" placeholder="Find a component…" aria-label="Find a component" />
      <Button label="Simulate" severity="secondary" :disabled="!!store.pending" @click="$emit('simulate')" />
      <Button v-if="!showDraftChanges" ref="connectButton" label="Connect ports" severity="secondary" :disabled="!!store.pending" @click="openAssistant()" />
      <Button v-if="!showDraftChanges" label="Auto layout" severity="secondary" :loading="layoutBusy" @click="layout" />
      <label v-if="model?.version === 2" class="inline"><input type="checkbox" v-model="showDraftChanges" aria-label="Draft changes"> Draft changes</label>
      <details v-if="!showDraftChanges" name="graph-toolbar" class="toolbar-menu" @keydown.esc="($event.currentTarget as HTMLDetailsElement).open = false"><summary>Groups</summary><div class="toolbar-menu-content">
        <Button label="Group selection" severity="secondary" :disabled="!selectedComponents.length && !selectedGroups.length" @click="group" />
        <Button :label="hasExpandedGroups ? 'Collapse all groups' : 'Expand all groups'" severity="secondary" :disabled="!hasGroups" @click="toggleGroups" />
      </div></details>
      <details name="graph-toolbar" class="toolbar-menu" @keydown.esc="($event.currentTarget as HTMLDetailsElement).open = false"><summary>Display</summary><div class="toolbar-menu-content">
        <label>Dependency highlighting<Select v-model="scope" :options="['all', 'upstream', 'downstream', 'both']" aria-label="Dependency highlighting" /></label>
        <label class="inline"><input type="checkbox" v-model="labels"> Link labels</label>
        <label v-if="model?.version === 2" class="inline"><input type="checkbox" v-model="showActivations" aria-label="Show activation links"> Activation links</label>
        <label>Link style<Select v-model="linkStyle" :options="linkStyles" option-label="label" option-value="value" aria-label="Link style" /></label>
      </div></details>
    </div>
    <DraftChanges v-if="showDraftChanges" :change="draftChange" :status="draftStatus" @close="draftChange = null" />
    <section v-if="!showDraftChanges && paths.length && !assistant" class="port-paths" aria-label="Connection path">
      <div v-for="path in paths" :key="path.label" class="port-path">
        <strong>{{ path.label }}</strong>
        <ol v-if="path.steps.length" :aria-label="path.label + ' path'">
          <li v-for="(step, index) in path.steps" :key="index">
            <button type="button" @click="openPortStep(path.steps, index, path.direction)">{{ step.endpoint }}</button>
          </li>
        </ol>
        <code v-else>{{ path.endpoint }}</code>
        <small v-if="!path.external && path.steps.at(-1)?.kind !== 'component'">Port mapping unavailable</small>
      </div>
    </section>
    <InsertComponent v-if="!showDraftChanges && selectedSubscription && model.version === 2 && !assistant" :key="store.project.model + ':' + selectedSubscription.id" :model="model" :subscription="selectedSubscription" />
    <form v-if="!showDraftChanges && assistant" class="connection-assistant" aria-label="Connect ports" @submit.prevent="previewConnection" @keydown.esc.stop="closeAssistant">
      <label>Publisher<select ref="sourceSelect" v-model="sourceKey" aria-label="Connection publisher"><option value="" disabled>Choose an output</option><option v-for="source in sourceOptions" :key="source.key" :value="source.key">{{ source.endpoint }}{{ source.external ? ' (external topic)' : '' }}</option></select></label>
      <label>Destination input<select v-model="target" aria-label="Connection destination" aria-describedby="connection-assessment"><option value="" disabled>Choose an input</option><option v-for="option in targetOptions" :key="option.endpoint" :value="option.endpoint">{{ option.endpoint }}{{ option.assessment ? ' — ' + statusLabel[option.assessment.status] : '' }}</option></select></label>
      <label>Subscription ID<input ref="idInput" v-model="subscriptionId" aria-label="Connection subscription ID" required /></label>
      <div class="actions"><Button type="submit" label="Preview connection" :disabled="!assessment || assessment.status === 'incompatible' || !subscriptionId.trim() || !!store.pending || store.busy" /><Button type="button" label="Cancel connection" severity="secondary" @click="closeAssistant" /></div>
      <p id="connection-assessment" role="status" :data-status="assessment?.status">{{ assessment ? statusLabel[assessment.status] + ' · ' + assessment.message : 'Choose a publisher and destination. Inputs with existing producers can receive another connection.' }}</p>
    </form>
    <p v-if="!showDraftChanges && connectionFeedback" class="connection-feedback" role="status">{{ connectionFeedback }}</p>
    <VueFlow v-model="elements" fit-view-on-init :is-valid-connection="validConnection" :multi-selection-key-code="['Shift', 'Control', 'Meta']" :delete-key-code="null" :min-zoom="0.15" :max-zoom="2"
      :nodes-draggable="!showDraftChanges" :nodes-connectable="!showDraftChanges"
      @nodes-initialized="revealNavigation" @node-click="selected" @node-double-click="expand" @edge-click="selectEdge"
      @edge-update-start="startMove" @edge-update="previewMove" @connect-start="startConnection" @connect-end="endConnection" @connect="connect" @node-drag-stop="position">
      <template #node-component="nodeProps"><ComponentNode v-bind="nodeProps" @draft-change="draftChange = $event" @port-hover="message => connectionFeedback = message" @input-select="inspectInput" @edit-component="store.editComponent" @open-subsystem="store.openSubsystem" @public-port-select="inspectPublicPort" /></template>
      <Background :gap="24" pattern-color="#c8d5e5" /><MiniMap pannable zoomable /><Controls />
    </VueFlow>
    <p v-if="!showDraftChanges" class="graph-caption">{{ Object.keys(store.project.documents[store.project.model]?.value?.components || {}).length }} components · {{ Object.keys(model?.subsystems || {}).length }} subsystems · {{ model?.subscriptions?.length || 0 }} subscriptions · {{ selectedComponents.length }} components selected · {{ selectedGroups.length }} groups selected · Shift/Ctrl/Cmd + click to select multiple · Shift + drag to select an area · drag between ports to connect</p>
    </div>
  </div>
</template>

<style scoped>
.subsystem-breadcrumbs, .definition-notice { padding: 8px 16px; margin: 0; font-size: 12px; background: #edf3fc; }
.subsystem-breadcrumbs button { border: none; background: none; color: #3159a4; cursor: pointer; }
.graph-overview { display: flex; flex-direction: column; flex: 1; min-height: 0; }
.graph-overview :deep(.vue-flow) { flex: 1; min-height: 0; }
.graph-overview :deep(.vue-flow__edgeupdater) { fill: #fff; stroke: #3159a4; stroke-width: 2; cursor: grab; }
.graph-overview :deep(.vue-flow__edgeupdater:hover) { fill: #e7efff; }
.port-paths { padding: 8px 16px; border-bottom: 1px solid #dce4ef; font-size: 12px; }
.port-path, .port-path ol { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px; }
.port-path strong { min-width: 75px; }
.port-path ol { list-style: none; margin: 0; padding: 0; }
.port-path li + li::before { content: '›'; padding-right: 6px; color: #64748b; }
.port-path button { border: 0; background: none; color: #3159a4; text-decoration: underline; padding: 2px 3px; }
.connection-assistant { display: flex; flex-wrap: wrap; align-items: end; gap: 12px; padding: 14px 16px; background: #f7f9fd; border-bottom: 1px solid #dce4ef; }
.connection-assistant label { min-width: 150px; flex: 1; font-size: 11px; }
.connection-assistant select, .connection-assistant input { width: 100%; min-height: 34px; padding: 6px; border: 1px solid #bcc9dd; border-radius: 5px; background: white; color: #334c6e; }
.connection-assistant p { width: 100%; font-size: 12px; line-height: 1.5; }
.connection-assistant [data-status=incompatible] { color: #a63838; }
.connection-assistant [data-status=compatible] { color: #187452; }
.connection-feedback { margin: 0; padding: 10px 16px; font-size: 12px; background: #f3f6fc; border-bottom: 1px solid #dce4ef; }
</style>
