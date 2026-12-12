<script setup lang="ts">
import { ref } from 'vue'
import Button from 'primevue/button'
import { useProject } from '../store'

defineEmits<{ skip: [] }>()
const store = useProject()
const preset = ref('example'), producer = ref('python'), receiver = ref('python')

function preview() {
  if (store.busy || store.pending) return
  store.command({ action: 'initialize_project', preset: preset.value,
    ...(preset.value === 'example' ? { producer: producer.value, receiver: receiver.value } : {}) })
}
</script>

<template>
  <main class="login-shell">
    <form class="login-card starter-card" @submit.prevent="preview">
      <h1>New project</h1>
      <p>{{ store.project.name }}</p>
      <fieldset>
        <legend>Starting point</legend>
        <label><input v-model="preset" type="radio" value="example" /> Runnable example</label>
        <label><input v-model="preset" type="radio" value="blank" /> Blank project</label>
      </fieldset>
      <template v-if="preset === 'example'">
        <p>A timer publishes a numbered tick every 0.5 seconds. The receiver prints each tick.</p>
        <div class="languages">
          <label>Producer language
            <select v-model="producer">
              <option v-for="(label, value) in store.project.starter_languages" :key="value" :value="value">{{ label }}</option>
            </select>
          </label>
          <label>Receiver language
            <select v-model="receiver">
              <option v-for="(label, value) in store.project.starter_languages" :key="value" :value="value">{{ label }}</option>
            </select>
          </label>
        </div>
      </template>
      <p v-else>Start with a model, a local deployment and a SDL schema.</p>
      <p v-if="store.error" role="alert" class="error">{{ store.error }}</p>
      <div class="actions">
        <Button type="submit" label="Preview project files" :loading="store.busy" :disabled="!!store.pending" />
        <Button type="button" label="Continue to editor" severity="secondary" :disabled="store.busy || !!store.pending" @click="$emit('skip')" />
      </div>
    </form>
  </main>
</template>

<style scoped>
.starter-card { width: min(520px, calc(100vw - 32px)); gap: 16px; }
fieldset { margin: 0; padding: 8px 12px 12px; border: 1px solid #dce4ef; border-radius: 6px; }
legend { padding-inline: 5px; font-size: 13px; font-weight: 600; }
fieldset label { flex-direction: row; align-items: center; padding-top: 6px; }
.languages { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
select { padding: 7px; border: 1px solid #bcc9dd; border-radius: 5px; color: inherit; background: #fff; }
.actions { display: flex; flex-wrap: wrap; gap: 8px; }
</style>
