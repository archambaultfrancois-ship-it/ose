<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import { assessConnection, inputs, publishers, statusLabel } from '../connections'
import { scalarText } from '../hints'
import { receptionFor } from '../reception'
import { useProject } from '../store'

const props = defineProps<{ model: any; subscription: any }>()
const store = useProject()
const opened = ref(false), component = ref(''), input = ref(''), output = ref(''), name = ref('')
const origin = computed(() => ({ endpoint: props.subscription.from_topic ?? props.subscription.from,
  external: 'from_topic' in props.subscription }))
const destinations = computed(() => inputs(props.model))
const sources = computed(() => publishers(props.model).filter(port => !port.external).map(port => port.endpoint))
const belongs = (endpoint: string, owner: string) => endpoint.startsWith(owner + '.')
const components = computed(() => Object.keys(props.model.components).filter(owner =>
  !belongs(props.subscription.to, owner) && (origin.value.external || !belongs(origin.value.endpoint, owner)) &&
  destinations.value.some(port => belongs(port, owner)) && sources.value.some(port => belongs(port, owner))))
const inPorts = computed(() => destinations.value.filter(port => belongs(port, component.value)))
const outPorts = computed(() => sources.value.filter(port => belongs(port, component.value)))
watch(component, () => { input.value = inPorts.value[0] || ''; output.value = outPorts.value[0] || '' })
const legs = computed(() => input.value && output.value ? [
  { source: origin.value, target: input.value },
  { source: { endpoint: output.value, external: false }, target: props.subscription.to },
].map(({ source, target }) => ({ source, target, policy: receptionFor(props.model, target).policy,
  assessment: assessConnection(store.project, source, target) })) : [])
const unchecked = computed(() => legs.value.some(leg => leg.assessment.status === 'unknown'))
const blocked = computed(() => store.busy || !!store.pending || !name.value.trim() || !legs.value.length ||
  legs.value.some(leg => leg.assessment.status === 'incompatible'))
function open() {
  name.value = props.subscription.id + '_in'
  component.value = components.value[0] || ''
  opened.value = true
}
async function preview() {
  if (blocked.value) return
  if (unchecked.value) { await store.validate(); return }
  if (await store.command({ action: 'insert_component', subscription: props.subscription.id, name: name.value.trim(),
    component: component.value, input: input.value.split('.')[1], output: output.value.split('.')[1] })) opened.value = false
}
</script>
<template>
  <div class="insert-component">
    <Button v-if="!opened" label="Insert component" severity="secondary" :disabled="store.busy || !!store.pending" @click="open" />
    <form v-else aria-label="Insert component on subscription" @submit.prevent="preview" @keydown.esc="opened = false">
      <strong>Insert on {{ subscription.id }}</strong>
      <p v-if="!components.length">Add an intermediate component with a message input and an output to this model.</p>
      <label>Component<select v-model="component" required><option v-for="owner in components" :key="owner">{{ owner }}</option></select></label>
      <label>Input<select v-model="input" required><option v-for="port in inPorts" :key="port">{{ port }}</option></select></label>
      <label>Output<select v-model="output" required><option v-for="port in outPorts" :key="port">{{ port }}</option></select></label>
      <label>Upstream subscription ID<input v-model="name" required /></label>
      <ul aria-live="polite"><li v-for="leg in legs" :key="leg.target">
        {{ leg.source.endpoint }} → {{ leg.target }} · {{ statusLabel[leg.assessment.status] }} ·
        {{ leg.policy.buffer }} ({{ scalarText(leg.policy.capacity) }}), {{ leg.policy.overflow }}, wait {{ scalarText(leg.policy.wait_timeout_ms) }} ms
        <span v-if="leg.assessment.status === 'incompatible'">{{ leg.assessment.message }}</span>
      </li></ul>
      <Button type="submit" :label="unchecked ? 'Check SDL contracts' : 'Preview insertion'"
        :disabled="blocked" />
      <Button type="button" label="Cancel" severity="secondary" @click="opened = false" />
    </form>
  </div>
</template>
<style scoped>
.insert-component { padding: 6px 16px; }
form { display: flex; flex-wrap: wrap; align-items: end; gap: 8px; }
label { display: grid; gap: 4px; font-size: 12px; }
ul { flex-basis: 100%; margin: 0; }
</style>
