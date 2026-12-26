<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { useProject } from '../store'
import { duration, samePublication, type Entry, type Timeline, type TimelineRun } from '../timeline'

const props = defineProps<{ run: TimelineRun; origin?: Entry; baseline?: TimelineRun; previous?: Timeline; offset?: bigint }>()
const store = useProject()
const visible = ref(false)
const pinned = ref(new Set<string>())
const values = shallowRef<Map<string, string>>()
const other = shallowRef<Map<string, string>>()
const status = ref(''), previousStatus = ref('')
const reference = computed(() => props.previous && props.origin && samePublication(props.previous, props.origin, props.offset))
const fields = computed(() => {
  const keys = new Set([...pinned.value, ...(values.value?.keys() ?? []), ...(other.value?.keys() ?? [])])
  return [...keys].sort((a, b) => Number(pinned.value.has(b)) - Number(pinned.value.has(a)))
})

// The SDL inspector represents nested messages as {type, fields} and enums as {type, name, value}.
function flatten(message: unknown) {
  const result = new Map<string, string>()
  function visit(value: any, path: string) {
    if (value?.fields && typeof value.type === 'string') {
      for (const [name, field] of Object.entries(value.fields)) visit(field, path ? path + '.' + name : name)
    } else if (Array.isArray(value) && value.length) {
      value.forEach((item, index) => visit(item, path + '[' + index + ']'))
    } else result.set(path, JSON.stringify(value))
  }
  visit(message, '')
  return result
}
function pin(name: string) {
  if (pinned.value.has(name)) pinned.value.delete(name)
  else pinned.value.add(name)
}
watch([() => props.origin, () => props.previous, () => props.offset, visible], async (_, __, cleanup) => {
  values.value = other.value = undefined
  status.value = previousStatus.value = ''
  if (!visible.value || !props.origin) return
  let stale = false
  cleanup(() => { stale = true })
  async function inspect(run: TimelineRun, event: Entry, target: typeof values, notice: typeof status) {
    if (!run.capture) { notice.value = 'No PCAPNG for this run.'; return }
    notice.value = 'Decoding…'
    try {
      const result = await store.api('simulation/' + run.id + '/publication/' + event.line)
      if (stale) return
      if (result.status === 'matched') {
        target.value = flatten(result.message)
        notice.value = ''
      } else {
        notice.value = result.status === 'ambiguous' ? 'Multiple records at this time and topic.' :
          result.status === 'unmatched' ? 'Capture identity mismatch.' : 'Topic unavailable in capture.'
      }
    } catch (reason) { if (!stale) notice.value = (reason as Error).message }
  }
  if (props.previous && props.baseline) {
    if (reference.value) void inspect(props.baseline, reference.value, other, previousStatus)
    else previousStatus.value = 'No unique publication at this time and topic.'
  }
  await inspect(props.run, props.origin, values, status)
})
</script>

<template>
  <div v-if="origin && (run.capture || baseline?.capture)" class="values">
    <button :aria-expanded="visible" @click="visible = !visible">{{ visible ? 'Hide' : 'Inspect' }} recorded values</button>
    <template v-if="visible">
      <small>{{ origin.topic }} · {{ duration(origin.time) }} · SDL preview</small>
      <small v-if="reference">Reference · {{ duration(reference.time) }}</small>
      <p v-if="status" role="status">Current · {{ status }}</p>
      <p v-if="previousStatus" role="status">Reference · {{ previousStatus }}</p>
      <table v-if="values || other">
        <thead><tr><th>Pin field</th><th v-if="previous">Reference</th><th>Current</th></tr></thead>
        <tbody>
          <tr v-for="name in fields" :key="name" :class="{ changed: values && other && values.get(name) !== other.get(name) }">
            <th><button :aria-pressed="pinned.has(name)" @click="pin(name)">{{ name }}</button></th>
            <td v-if="previous">{{ other?.get(name) ?? '—' }}</td>
            <td>{{ values?.get(name) ?? '—' }}</td>
          </tr>
        </tbody>
      </table>
      <small>Highlighted fields differ in the preview. Arrays and long strings may be abbreviated.</small>
    </template>
  </div>
</template>

<style scoped>
.values { margin:6px 0; font-size:11px }
table { width:100%; table-layout:fixed; text-align:left }
td, th { vertical-align:top; border-bottom:1px solid #e4eaf3; padding:3px; white-space:pre-wrap }
.changed { background:#fff0d6 }
button { padding:3px; color:#274668; background:#edf2fa; border:0; border-radius:4px; overflow-wrap:anywhere }
button[aria-pressed=true] { background:#2447b5; color:white }
small { display:block }
</style>
