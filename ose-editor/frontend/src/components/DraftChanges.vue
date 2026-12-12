<script setup lang="ts">
import { draftJson, draftStyles, type DraftChange } from '../draft-changes'
defineProps<{ change: DraftChange | null; status: string }>()
defineEmits<{ close: [] }>()
</script>

<template>
  <section class="draft-review" aria-label="Draft changes">
    <div class="draft-legend">
      <span v-for="(style, kind) in draftStyles" :key="kind" :style="{ color: style.color }">
        <b>{{ style.mark }}</b> {{ style.label }}
      </span>
      <span v-if="status" role="status">{{ status }}</span>
    </div>
    <div v-if="change" class="draft-details">
      <div class="draft-heading">
        <strong :style="{ color: draftStyles[change.kind].color }">{{ draftStyles[change.kind].label }} · {{ change.name }}</strong>
        <button type="button" @click="$emit('close')">Close</button>
      </div>
      <div class="draft-values">
        <div><strong>Saved</strong><pre>{{ draftJson(change.before) }}</pre></div>
        <div><strong>Draft</strong><pre>{{ draftJson(change.after) }}</pre></div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.draft-review { padding: 8px 16px; background: #f7f9fd; border-bottom: 1px solid #dce4ef; font-size: 12px; }
.draft-legend, .draft-heading { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
.draft-heading { justify-content: space-between; margin-block: 8px; }
.draft-values { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
pre { max-height: 120px; overflow: auto; margin: 4px 0 0; padding: 6px; background: #fff; }
</style>
