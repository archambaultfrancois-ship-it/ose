<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import Button from 'primevue/button'
import { assessConnection, inputs, publishers, statusLabel } from '../connections'
import { scalarText } from '../hints'
import { receptionFor } from '../reception'
import { useProject } from '../store'

const props = defineProps<{ model: any; subscription: any }>()
const store = useProject()
const opened = ref(false), component = ref(''), input = ref(''), output = ref(''), name = ref('')
const componentName = ref(''), nameField = ref<HTMLInputElement>()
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
const creating = computed(() => component.value === '')
const newName = computed(() => componentName.value.trim())
const componentError = computed(() => {
  if (!creating.value || !newName.value) return ''
  if (!/^[A-Za-z][A-Za-z0-9_]*$/.test(newName.value)) return 'Start with a letter and use only letters, digits or underscores.'
  if (Object.hasOwn(props.model.components, newName.value)) return 'A component or subsystem already uses this name.'
  return ''
})
const route = computed(() => {
  const assess = (source: typeof origin.value, target: string) => assessConnection(store.project, source, target)
  if (creating.value) {
    if (!newName.value || componentError.value) return []
    return [
      { source: origin.value, target: newName.value + '.in', assessment: null },
      { source: { endpoint: newName.value + '.out', external: false }, target: props.subscription.to,
        assessment: assess(origin.value, props.subscription.to) },
    ]
  }
  if (!input.value || !output.value) return []
  const publisher = { endpoint: output.value, external: false }
  return [
    { source: origin.value, target: input.value, assessment: assess(origin.value, input.value) },
    { source: publisher, target: props.subscription.to, assessment: assess(publisher, props.subscription.to) },
  ]
})
const legs = computed(() => route.value.map(leg => ({ ...leg, policy: receptionFor(props.model, leg.target).policy })))
const unchecked = computed(() => legs.value.some(leg => leg.assessment?.status === 'unknown'))
const idTaken = (id: string) => props.model.subscriptions.some((sub: any) => sub.id === id)
const blocked = computed(() => store.busy || !!store.pending || !name.value.trim() || idTaken(name.value.trim()) ||
  !legs.value.length || legs.value.some(leg => leg.assessment?.status === 'incompatible'))
async function open() {
  const base = props.subscription.id + '_in'
  name.value = base
  for (let suffix = 2; idTaken(name.value); suffix++) name.value = base + '_' + suffix
  component.value = ''
  componentName.value = ''
  opened.value = true
  await nextTick()
  nameField.value?.focus()
}
async function preview() {
  if (blocked.value) return
  if (unchecked.value) { await store.validate(); return }
  const selection = creating.value ? { component: newName.value, create: true } :
    { component: component.value, input: input.value.split('.')[1], output: output.value.split('.')[1] }
  if (await store.command({ action: 'insert_component', subscription: props.subscription.id,
    name: name.value.trim(), ...selection })) opened.value = false
}
</script>
<template>
  <div class="insert-component">
    <Button v-if="!opened" label="Insert component" severity="secondary" :disabled="store.busy || !!store.pending" @click="open" />
    <form v-else aria-label="Insert component on subscription" @submit.prevent="preview" @keydown.esc="opened = false">
      <strong>Insert on {{ subscription.id }}</strong>
      <label v-if="components.length">Component<select v-model="component">
        <option value="">New component</option>
        <option v-for="owner in components" :key="owner">{{ owner }}</option>
      </select></label>
      <label v-if="creating">Component name<input ref="nameField" v-model="componentName" required />
        <span v-if="componentError" role="alert">{{ componentError }}</span>
      </label>
      <template v-else>
        <label>Input<select v-model="input" required><option v-for="port in inPorts" :key="port">{{ port }}</option></select></label>
        <label>Output<select v-model="output" required><option v-for="port in outPorts" :key="port">{{ port }}</option></select></label>
      </template>
      <label>Upstream subscription ID<input v-model="name" required />
        <span v-if="idTaken(name.trim())" role="alert">This subscription ID already exists.</span>
      </label>
      <ul aria-live="polite"><li v-for="leg in legs" :key="leg.target">
        {{ leg.source.endpoint }} → {{ leg.target }} ·
        {{ leg.assessment ? statusLabel[leg.assessment.status] : 'Same schema as publisher' }} ·
        {{ leg.policy.buffer }} ({{ scalarText(leg.policy.capacity) }}), {{ leg.policy.overflow }}, wait {{ scalarText(leg.policy.wait_timeout_ms) }} ms
        <span v-if="leg.assessment?.status === 'incompatible'">{{ leg.assessment.message }}</span>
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
