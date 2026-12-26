<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useProject } from '../store'
import { duration, type Check, type Entry, type Timeline, type TimelineRun, type WindowBounds } from '../timeline'

const props = defineProps<{ run: TimelineRun; data: Timeline; selected: Entry; marker?: Entry; clean: boolean }>()
const emit = defineEmits<{ started: []; jump: [entry: Entry] }>()
const store = useProject()
const horizon = computed(() => props.data.instants.at(-1)!.time)
const suggestion = computed(() => {
  const a = props.marker?.time, b = props.selected.time
  if (a == null || a === b) return { from_ns: '0', until_ns: String(horizon.value) }
  return { from_ns: String(a < b ? a : b), until_ns: String(a < b ? b : a) }
})
const panel = ref(false)
const kind = ref<Check['kind']>('count')
const topic = ref(''), reader = ref(''), component = ref('')
const limit = ref('0'), busy = ref(false), error = ref('')
const topics = computed(() => [...new Set([...props.data.publications.values()].map(e => e.topic!).filter(Boolean))].sort())
const checks = ref<Check[]>([...(props.run.case?.checks ?? [])])
const pause = ref(props.run.case?.pause ?? null)
const hasWindow = computed(() => props.marker && props.marker.time !== props.selected.time)
const observed = computed(() => {
  const start = BigInt(suggestion.value.from_ns), end = BigInt(suggestion.value.until_ns)
  let count = 0
  for (const event of props.data.publications.values()) {
    if (event.topic === topic.value && event.time >= start && event.time < end) count++
  }
  return count
})
const valid = computed(() => topic.value && /^\d{1,20}$/.test(limit.value) && BigInt(limit.value) < 2n ** 64n
  && (kind.value !== 'read' || reader.value))
const scenario = computed(() => ({ version: 1, duration_ns: String(horizon.value), pause: pause.value, checks: checks.value }))
const available = computed(() => !!pause.value || checks.value.length > 0)

watch(() => props.selected, event => {
  if (event.component) component.value = event.component
  const publication = event.message && props.data.publications.get(event.message)
  if (publication) {
    topic.value = publication.topic!
    if (event.component && (event.read || event.kind === 'tick')) reader.value = event.component
  }
  if (!topic.value) topic.value = topics.value[0] ?? ''
}, { immediate: true })
function add() {
  if (!valid.value || checks.value.length >= 32) return
  checks.value.push({ ...suggestion.value, topic: topic.value, kind: kind.value, limit: limit.value,
    ...(kind.value === 'read' ? { reader: reader.value } : {}) })
}
async function runCase() {
  if (!props.clean || busy.value || !available.value) return
  busy.value = true
  error.value = ''
  try {
    await store.api('simulation', {
      revision: store.project.revision, deployment: props.run.deployment, duration: props.run.duration,
      topics: props.run.topics, case: scenario.value,
    })
    emit('started')
  } catch (reason) { error.value = (reason as Error).message }
  finally { busy.value = false }
}
async function download(file: 'case' | 'runner' | 'junit') {
  error.value = ''
  try {
    let blob: Blob
    if (file === 'case') blob = new Blob([JSON.stringify(scenario.value, null, 2)], { type: 'application/json' })
    else {
      const target = file === 'runner' ? 'runner' : props.run.id + '/junit'
      const response = await fetch('/api/v1/simulation/' + target, { headers: { Authorization: 'Bearer ' + store.token } })
      if (!response.ok) throw Error('Could not download ' + file)
      blob = await response.blob()
    }
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = { case: 'case.json', runner: 'timeline_case.py', junit: 'junit.xml' }[file]
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (reason) { error.value = (reason as Error).message }
}
function windowLabel(item: WindowBounds) {
  return '[' + duration(BigInt(item.from_ns)) + ', ' + duration(BigInt(item.until_ns)) + ')'
}
</script>

<template>
  <div class="case">
    <button :aria-expanded="panel" @click="panel = !panel">{{ panel ? 'Close scenario' : 'Create test or variant' }}</button>
    <template v-if="run.result?.checks">
      <strong role="status">{{ run.result.checks.filter(item => item.passed).length }}/{{ run.result.checks.length }} checks passed</strong>
      <button @click="download('junit')">Download JUnit</button>
      <div v-for="(item, idx) in run.result.checks" :key="idx" :class="{ error: !item.passed }">
        {{ item.passed ? 'Pass' : 'Fail' }} · {{ run.case?.checks[idx].topic }} · {{ item.detail }}
        <button v-if="item.line" @click="emit('jump', data.events.find(event => event.line === item.line)!)">Show evidence</button>
      </div>
    </template>
    <div v-if="panel">
      <p>Set A and move to B to use a window. Start included, end excluded. Times are virtual.</p>
      <strong>New rule · {{ windowLabel(suggestion) }}</strong>
      <div class="fields">
        <label>Topic<select v-model="topic"><option v-for="name in topics" :key="name">{{ name }}</option></select></label>
        <label>Expectation<select v-model="kind">
          <option value="count">Exact publication count</option>
          <option value="silence">Maximum silence</option>
          <option value="read">Read every message within</option>
        </select></label>
        <label v-if="kind === 'read'">Reader<select v-model="reader"><option v-for="name in data.components" :key="name">{{ name }}</option></select></label>
        <label>{{ kind === 'count' ? 'Count' : 'Limit (ns)' }}<input v-model="limit" inputmode="numeric" /></label>
        <button :disabled="!valid || checks.length >= 32" @click="add">Add check</button>
      </div>
      <p v-if="topic">Source run · {{ observed }} publications on {{ topic }}
        <button v-if="kind === 'count'" @click="limit = String(observed)">Use observed count</button>
      </p>
      <p v-if="kind === 'silence'">Includes gaps at both boundaries. Requires at least one publication.</p>
      <p v-if="kind === 'read'">Each publication in the window must have an observed read by this component before or at the deadline. Reads may occur after B.</p>
      <div class="fields">
        <label>Suspend component<select v-model="component"><option v-for="name in data.components" :key="name">{{ name }}</option></select></label>
        <button :disabled="!hasWindow || !component || BigInt(suggestion.until_ns) >= horizon"
                @click="pause = { component, ...suggestion }">Suspend A → B</button>
        <small>Choose two times. Resume before the simulation ends.</small>
      </div>
      <p v-if="pause">Suspend {{ pause.component }} · {{ windowLabel(pause) }}
        <button @click="pause = null">Remove suspension</button></p>
      <ol><li v-for="(check, i) of checks" :key="i">
        {{ check.topic }} · {{ windowLabel(check) }} · {{ check.kind === 'count' ? 'count =' : check.kind === 'read' ? 'read by ' + check.reader + ' ≤' : 'silence ≤' }}
        {{ check.limit }} {{ check.kind === 'count' ? '' : 'ns' }}
        <button @click="checks.splice(i, 1)">Remove</button>
      </li></ol>
      <p v-if="!clean">Save changes and run the current revision before testing a variant.</p>
      <button :disabled="!clean || busy || !available" @click="runCase">Run from start</button>
      <button :disabled="!available" @click="download('case')">Export case.json</button>
      <button @click="download('runner')">Download CLI runner</button>
      <p>After building the same deployment, use <code>python3 timeline_case.py case.json --plan build/plan.json --junit junit.xml</code></p>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.case { padding:5px 8px; margin-bottom:6px; border-left:3px solid #347a62; background:#f3f9f7 }
.fields { display:flex; flex-wrap:wrap; gap:7px; align-items:end; margin:5px 0 }
select, input { max-width:225px; padding:4px; background:white; border:1px solid #c6d6d2; border-radius:4px }
input { width:125px }
button { margin:2px 6px 2px 0; background:#dfeee9; color:#184b3f; padding:4px 8px; border:0; border-radius:4px }
button:disabled { opacity:.5 }
button:hover:enabled { background:#cae7dd }
</style>
