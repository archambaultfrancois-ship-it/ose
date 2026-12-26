<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Button from 'primevue/button'
import { useProject } from '../store'

type Simulation = {
  id: string; revision: string; deployment: string; duration: number
  state: 'building' | 'running' | 'stopping' | 'finished' | 'stopped' | 'failed'
  error?: string; log: string; trace: boolean; capture?: boolean; topics?: string[]
  result?: { checks?: { passed: boolean; detail: string; line: number | null }[]; time_ns: string; ticks: number; publications: number; stop_reason: string }
}

const emit = defineEmits<{ timeline: [run: Simulation] }>()
const props = defineProps<{ deployment?: string }>()
const store = useProject()
const run = ref<Simulation | null>(null), deployment = ref(''), duration = ref<number | string>(3)
const loading = ref(true), busy = ref(false), error = ref('')
const active = computed(() => !!run.value && ['building', 'running', 'stopping'].includes(run.value.state))
const unsaved = computed(() => store.project.sources_dirty || Object.keys(store.sourceDrafts).length > 0)
const deployments = computed(() => (store.project.root_deployments || []).filter((name: string) => {
  const document = store.project.documents[name]
  return document?.value && !document.stale && (document.value.execution ?? 'local') === 'local'
}))
watch([deployments, () => props.deployment], ([options, requested]) => {
  if (requested && options.includes(requested)) deployment.value = requested
  else if (!options.includes(deployment.value)) deployment.value = options[0] || ''
}, { immediate: true })
const canRun = computed(() => !loading.value && !busy.value && !store.busy && !store.pending && !active.value &&
  !unsaved.value && !!deployment.value && Number.isFinite(duration.value) && Number(duration.value) > 0)

const topics = ref('')
let timer: ReturnType<typeof setTimeout> | undefined
let generation = 0
async function update(request: () => Promise<Simulation | null>) {
  const current = ++generation
  clearTimeout(timer)
  try {
    const snapshot = await request()
    if (generation === current) {
      if (!run.value && snapshot?.topics) topics.value = snapshot.topics.join(', ')
      run.value = snapshot
    }
  } catch (failure) {
    if (generation === current) error.value = (failure as Error).message
  } finally {
    if (generation === current) {
      loading.value = false
      if (active.value) timer = setTimeout(refresh, 400)
    }
  }
}
function refresh() { void update(() => store.api('simulation')) }
onMounted(refresh)
onBeforeUnmount(() => { ++generation; clearTimeout(timer) })

async function command(request: () => Promise<Simulation>) {
  busy.value = true; error.value = ''
  try { await update(request) } finally { busy.value = false }
}
async function start() {
  if (!canRun.value) return
  await command(() => store.api('simulation', {
    revision: store.project.revision, deployment: deployment.value, duration: duration.value,
    ...(topics.value.trim() ? { topics: topics.value.split(',').map(topic => topic.trim()) } : {}),
  }))
  if (error.value) refresh()
}
function stop() {
  if (run.value && active.value && !busy.value) {
    const id = run.value.id
    void command(() => store.api('simulation/' + id, undefined, 'DELETE'))
  }
}
async function download(file: 'trace' | 'capture') {
  if (!run.value?.trace) return
  const id = run.value.id
  try {
    const response = await fetch('/api/v1/simulation/' + id + '/' + file, {
      headers: { Authorization: 'Bearer ' + store.token },
    })
    if (!response.ok) throw new Error('Simulation download failed')
    const url = URL.createObjectURL(await response.blob())
    const link = document.createElement('a')
    link.href = url; link.download = 'simulation-' + id + (file === 'trace' ? '.jsonl' : '.pcapng')
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (failure) {
    error.value = (failure as Error).message
  }
}
</script>

<template>
  <section class="simulation-panel">
    <p>Runs the saved application's build commands and handlers locally.</p>
    <p v-if="unsaved">Save the application sources before starting a simulation.</p>
    <p v-else-if="!deployments.length">Choose or create a local deployment in the project.</p>
    <form class="simulation-controls" @submit.prevent="start">
      <label>Deployment
        <select v-model="deployment" aria-label="Simulation deployment" :disabled="active || busy" required>
          <option v-for="name in deployments" :key="name" :value="name">{{ name }}</option>
        </select>
      </label>
      <label>Duration (simulated seconds)
        <input v-model.number="duration" type="number" step="any" min="0" aria-label="Simulation duration" :disabled="active || busy" required />
      </label>
      <label>Record topics (optional)
        <input v-model="topics" type="text" aria-label="Record topics" placeholder="producer.out, sensor_*.frame"
               :disabled="active || busy" />
      </label>
      <Button type="submit" :label="run ? 'Run again' : 'Start simulation'" :disabled="!canRun" />
      <Button v-if="active" type="button" label="Stop" severity="secondary" :disabled="busy || run?.state === 'stopping'" @click="stop" />
    </form>
    <small>Comma-separated topic patterns. Matching payloads are saved locally in a PCAPNG for this run.</small>
    <p>Saved revision <code>{{ store.project.saved_revision }}</code></p>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <template v-if="run">
      <p role="status" class="simulation-status">
        <strong>{{ run.state }}</strong> · {{ run.deployment }} · revision <code>{{ run.revision }}</code>
      </p>
      <p v-if="run.error" role="alert" class="error">{{ run.error }}</p>
      <p v-if="run.result">{{ Number(run.result.time_ns) / 1e9 }} simulated seconds · {{ run.result.ticks }} ticks · {{ run.result.publications }} publications · {{ run.result.stop_reason }}</p>
      <p v-for="(check, index) in run.result?.checks" :key="index" :class="{ error: !check.passed }">
        {{ check.passed ? 'Pass' : 'Fail' }} · {{ check.detail }}
      </p>
      <pre class="simulation-log" tabindex="0" aria-label="Simulation log">{{ run.log || 'Waiting for process output…' }}</pre>
      <Button v-if="run.trace" type="button" label="Open timeline" @click="emit('timeline', run)" />
      <Button v-if="run.capture" type="button" label="Download PCAPNG" severity="secondary" @click="download('capture')" />
      <Button v-if="run.trace" type="button" label="Download trace" severity="secondary" @click="download('trace')" />
    </template>
  </section>
</template>

<style scoped>
.simulation-panel { display: grid; gap: 12px; }
.simulation-panel > p { font-size: 13px; }
.simulation-controls { display: flex; flex-wrap: wrap; align-items: end; gap: 10px; }
.simulation-controls select, .simulation-controls input { min-height: 34px; padding: 5px 8px; border: 1px solid #bcc9dd; border-radius: 5px; background: #fff; }
.simulation-controls input { width: 10rem; }
.simulation-status strong { color: #3159a4; text-transform: capitalize; }
.simulation-log { margin: 0; min-height: 80px; max-height: 35vh; padding: 10px; overflow: auto; background: #f5f7fb; border: 1px solid #dce4ef; border-radius: 5px; }
</style>
