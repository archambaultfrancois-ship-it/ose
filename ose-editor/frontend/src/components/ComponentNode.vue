<script setup lang="ts">
import { computed, useId } from 'vue'
import { Handle, Position } from '@vue-flow/core'
import { statusLabel } from '../connections'
import { draftStyles, type DraftChange } from '../draft-changes'
import type { HandlerTarget } from '../source-location'
import type { PortDirection } from '../subsystems'
const props = defineProps<{ data: any; selected?: boolean }>()
const emit = defineEmits<{ 'port-hover': [message: string]; 'input-select': [component: string, port: string]; 'edit-component': [component: string]; 'open-subsystem': [name: string]; 'public-port-select': [endpoint: string, direction: PortDirection]; 'draft-change': [change: DraftChange]; 'open-handler': [target: HandlerTarget] }>()
const marker = useId()
const component = computed(() => props.data.kind === 'component')
const rows = computed(() => Math.max(props.data.inputs.length, props.data.outputs.length, 1))
const arrows = computed(() => (props.data.activations || []).flatMap((link: any, index: number) => {
  const from = props.data.inputs.findIndex((port: any) => port.port === link.input)
  const to = props.data.outputs.findIndex((port: any) => port.port === link.output)
  if (from < 0 || to < 0) return []
  const y1 = from * 64 + 32 + (link.event === 'timeout' ? 5 : -5), y2 = to * 64 + 32
  return [{ ...link, index, d: 'M 156 ' + y1 + ' C 195 ' + y1 + ', 205 ' + y2 + ', 240 ' + y2 }]
}))
function inspect(port: any) { emit('input-select', port.component, port.port) }
function openHandler(port?: string) {
  emit('open-handler', { file: props.data.handler, ...(port ? { callback: 'on_' + port } : {}) })
}
</script>
<template>
  <div class="component-node" :class="[data.kind, { selected, 'execution-component': component, 'folded-subsystem': data.subsystem }]" :data-draft-change="data.change?.kind">
    <header><span class="node-icon">{{ data.kind === 'external' ? '↗' : data.kind === 'group' ? '▣' : '◇' }}</span><strong>{{ data.name }}</strong><button v-if="data.subsystem && !data.review" class="nodrag nopan open-definition" :aria-label="'Open definition ' + data.name" title="Open definition" :disabled="data.definition?.unresolved" @click.stop="emit('open-subsystem', data.name)" @dblclick.stop>↗</button><small>{{ data.change ? draftStyles[data.change.kind as keyof typeof draftStyles].label : data.subsystem ? 'subsystem' : data.kind }}</small>
      <button v-if="component && data.handler && !data.review" class="nodrag nopan handler-button" :aria-label="'Open handler for ' + data.name" :title="data.handler" @click.stop="openHandler()" @dblclick.stop>Code ↗</button>
      <button v-if="component && !data.review" class="nodrag nopan edit-component" :aria-label="'Edit component ' + data.name" title="Edit component" @click.stop="emit('edit-component', data.name)" @dblclick.stop>✎</button>
    </header>
    <div v-if="!data.subsystem" class="node-trigger">
      <template v-if="component">{{ data.activations.length }} activation link(s)<template v-if="!data.handler && !data.review"> · Handler source unavailable</template></template>
      <template v-else>{{ data.kind === 'group' ? 'Visual group · double-click to expand' : 'External publisher' }}</template>
    </div>
    <div v-if="component" class="execution-ports" :style="{ minHeight: rows * 64 + 'px' }">
      <svg v-if="data.showActivations" class="activation-arrows" :viewBox="'0 0 400 ' + rows * 64" aria-label="Input event to output activation links">
        <defs><marker :id="marker" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto-start-reverse"><path d="M 0 0 L 6 3 L 0 6 z" fill="context-stroke" /></marker></defs>
        <path v-for="arrow in arrows" :key="arrow.index" :d="arrow.d" :class="arrow.event" :marker-end="'url(#' + marker + ')'"><title>{{ arrow.input }} · {{ arrow.event }} → {{ arrow.output }}</title></path>
      </svg>
      <div class="execution-inputs">
        <div v-for="port in data.inputs" :key="port.endpoint" class="node-port input execution-port" :data-mode="port.mode" :data-draft-change="port.change?.kind" :data-connection-status="port.assistance?.status" :title="port.assistance?.message" @pointerenter="port.assistance && emit('port-hover', port.endpoint + ' · ' + port.assistance.message)">
          <Handle v-if="port.connectable || port.historicalHandle" :id="port.endpoint" type="target" :position="Position.Left" />
          <button v-if="port.change" class="nodrag nopan inspect-input draft-port" :aria-label="'Review input ' + port.endpoint" @click.stop="emit('draft-change', port.change)">{{ draftStyles[port.change.kind as keyof typeof draftStyles].mark }} {{ port.name }}</button>
          <button v-else-if="!data.review" class="nodrag nopan inspect-input" :aria-label="'Edit input ' + port.endpoint" @click.stop="inspect(port)">{{ port.name }}</button>
          <span v-else>{{ port.name }}</span>
          <div class="activation-badges">
            <template v-for="badge in port.badges" :key="badge.kind">
              <button v-if="badge.kind !== 'pull' && data.handler && !data.review" type="button" class="activation-badge nodrag nopan" :data-kind="badge.kind"
                :aria-label="badge.label + ' · Open on_' + port.port + ' for ' + data.name" :title="badge.label + ' · Open on_' + port.port"
                @click.stop="openHandler(port.port)" @dblclick.stop>{{ badge.label }} ↗</button>
              <span v-else class="activation-badge" :data-kind="badge.kind" :title="badge.label">{{ badge.label }}</span>
            </template>
          </div>
          <small v-if="port.publicAliases?.length" class="public-port">Public · {{ port.publicAliases.join(', ') }}</small><code v-if="port.root">{{ port.root }}</code>
          <small v-if="port.assistance" class="connection-marker">{{ statusLabel[port.assistance.status as keyof typeof statusLabel] }}</small>
          <small v-else-if="port.reception?.subscriptions.length">{{ port.reception.subscriptions.length }} link(s) · {{ port.reception.policy.buffer }}</small>
        </div>
      </div>
      <div class="execution-outputs">
        <div v-for="port in data.outputs" :key="port.endpoint" class="node-port output execution-port" :data-draft-change="port.change?.kind" :data-connection-status="port.assistance?.status" :title="port.assistance?.message" @pointerenter="port.assistance && emit('port-hover', port.endpoint + ' · ' + port.assistance.message)">
          <button v-if="port.change" class="nodrag nopan inspect-input draft-port" :aria-label="'Review output ' + port.endpoint" @click.stop="emit('draft-change', port.change)">{{ draftStyles[port.change.kind as keyof typeof draftStyles].mark }} {{ port.name }}</button>
          <span v-else>{{ port.name }}<small v-if="port.publicAliases?.length" class="public-port">Public · {{ port.publicAliases.join(', ') }}</small></span><code>{{ port.root }}</code><small v-if="port.assistance">{{ statusLabel[port.assistance.status as keyof typeof statusLabel] }}</small>
          <Handle :id="port.endpoint" type="source" :position="Position.Right" />
        </div>
      </div>
    </div>
    <div v-else-if="data.subsystem" class="subsystem-ports" :style="{ minHeight: rows * 34 + 'px' }">
      <div v-for="direction in ['inputs', 'outputs']" :key="direction" class="subsystem-port-column">
        <div v-for="port in data[direction]" :key="port.endpoint" class="node-port" :data-draft-change="port.change?.kind" :class="direction === 'inputs' ? 'input' : 'output'" :data-connection-status="port.assistance?.status" :title="port.assistance?.message" @pointerenter="port.assistance && emit('port-hover', port.endpoint + ' · ' + port.assistance.message)">
          <Handle v-if="direction === 'outputs' || port.connectable !== false || port.historicalHandle" :id="port.endpoint" :type="direction === 'inputs' ? 'target' : 'source'" :position="direction === 'inputs' ? Position.Left : Position.Right" />
          <button v-if="port.change" class="nodrag nopan inspect-input draft-port" :aria-label="'Review ' + (direction === 'inputs' ? 'input ' : 'output ') + port.endpoint" @click.stop="emit('draft-change', port.change)">{{ draftStyles[port.change.kind as keyof typeof draftStyles].mark }} {{ port.name }}</button>
          <button v-else-if="!data.review" class="nodrag nopan inspect-input" :aria-label="'Follow public ' + (direction === 'inputs' ? 'input ' : 'output ') + port.endpoint" @click.stop="emit('public-port-select', port.endpoint, direction as PortDirection)">{{ port.name }}</button>
          <span v-else>{{ port.name }}</span>
        </div>
      </div>
    </div>
    <div v-else class="node-ports">
      <div v-for="port in data.inputs" :key="'i' + port.endpoint" class="node-port input" :data-draft-change="port.change?.kind" :data-connection-status="port.assistance?.status" :title="port.assistance?.message" @pointerenter="port.assistance && emit('port-hover', port.endpoint + ' · ' + port.assistance.message)">
        <Handle v-if="port.connectable !== false || port.historicalHandle" :id="port.endpoint" type="target" :position="Position.Left" />
        <span><button v-if="port.change" class="nodrag nopan inspect-input draft-port" :aria-label="'Review input ' + port.endpoint" @click.stop="emit('draft-change', port.change)">{{ draftStyles[port.change.kind as keyof typeof draftStyles].mark }} {{ port.name }}</button><button v-else-if="data.kind === 'subsystem' && !data.review" class="nodrag nopan inspect-input" :aria-label="'Follow public input ' + port.endpoint" @click.stop="emit('public-port-select', port.endpoint, 'inputs')">{{ port.name }}</button><template v-else>{{ port.name }}</template><small v-if="port.mode"> {{ port.mode === 'timer' ? port.label : port.mode === 'pull' ? 'Pull · passive' : 'Push' }}</small></span>
        <code>{{ port.root }}</code><small v-if="port.assistance" class="connection-marker">{{ statusLabel[port.assistance.status as keyof typeof statusLabel] }}</small><small v-else-if="port.reception?.subscriptions.length">{{ port.reception.subscriptions.length }} link(s) · {{ port.reception.conflict ? 'QoS conflict' : port.reception.policy.buffer }}</small>
      </div>
      <div v-for="port in data.outputs" :key="'o' + port.endpoint" class="node-port output" :data-draft-change="port.change?.kind" :data-connection-status="port.assistance?.status" :title="port.assistance?.message" @pointerenter="port.assistance && emit('port-hover', port.endpoint + ' · ' + port.assistance.message)">
        <button v-if="port.change" class="nodrag nopan inspect-input draft-port" :aria-label="'Review output ' + port.endpoint" @click.stop="emit('draft-change', port.change)">{{ draftStyles[port.change.kind as keyof typeof draftStyles].mark }} {{ port.name }}</button>
        <button v-else-if="data.kind === 'subsystem' && !data.review" class="nodrag nopan inspect-input" :aria-label="'Follow public output ' + port.endpoint" @click.stop="emit('public-port-select', port.endpoint, 'outputs')">{{ port.name }}</button>
        <span v-else>{{ port.name }}</span>
        <code>{{ port.root }}</code><small v-if="port.assistance" class="connection-marker">{{ statusLabel[port.assistance.status as keyof typeof statusLabel] }}</small><Handle :id="port.endpoint" type="source" :position="Position.Right" />
      </div>
    </div>
  </div>
</template>
<style scoped>
.component-node.group { background: #e1ebfa; }
.component-node.group .node-port { background: transparent; }
.open-definition { padding: 2px 4px; border: 0; background: none; color: #3159a4; font-size: 14px; line-height: 16px; }
.subsystem-ports { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); padding: 6px 0; box-sizing: content-box; }
.subsystem-port-column { display: flex; flex-direction: column; justify-content: center; }
.subsystem-ports .node-port { min-height: 34px; overflow-wrap: anywhere; }
.subsystem-ports .output { justify-content: flex-end; text-align: right; }
.edit-component { border: 0; background: none; color: #3159a4; padding: 2px 6px; font-size: 18px; cursor: pointer; }
.node-port[data-connection-status=compatible] { background: #eaf7f0; outline: 1px solid #3a926a; }
.node-port[data-connection-status=incompatible] { background: #fff0ef; color: #9b3535; }
.node-port[data-connection-status=unknown] { background: #fff8e6; outline: 1px dashed #b68a2e; }
.connection-marker { font-weight: 600; }
[data-draft-change=added] { --draft-color: #187047; --draft-tint: #e7f7ee; }
[data-draft-change=modified] { --draft-color: #6741a5; --draft-tint: #f1eafb; }
[data-draft-change=removed] { --draft-color: #a42e43; --draft-tint: #fcebf0; }
.component-node[data-draft-change] { border-color: var(--draft-color); outline: 2px solid var(--draft-color); }
.component-node[data-draft-change] > header { background: var(--draft-tint); }
.component-node[data-draft-change] > header > small { color: var(--draft-color); }
.component-node[data-draft-change=removed] { outline-style: dashed; }
.node-port[data-draft-change] { background: var(--draft-tint); border: 1px solid var(--draft-color); }
.node-port[data-draft-change=removed] { border-style: dashed; }
.draft-port { color: var(--draft-color); font-weight: 600; text-decoration: underline; }
.execution-component { width: 400px; }
.execution-ports { position: relative; display: grid; grid-template-columns: 156px 156px; justify-content: space-between; }
.execution-port { height: 64px; display: flex; flex-direction: column; justify-content: center; align-items: stretch; gap: 2px; overflow: visible; }
.execution-port > span, .inspect-input { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.execution-port code { max-width: 100%; }
.inspect-input { background: none; border: 0; text-align: left; padding: 0; color: #3159a4; font-size: 11px; }
.public-port { display: block; color: #3159a4; overflow-wrap: anywhere; }
.handler-button { flex: none; border: 1px solid #d5e0f6; border-radius: 4px; background: #f1f5fe; color: #284a9a; padding: 3px 6px; font-size: 10px; }
.activation-badges { display: flex; align-items: center; gap: 3px; min-width: 0; }
.activation-badge { border: 0; border-radius: 4px; padding: 2px 3px; background: #e9f0fd; color: #284a8a; font-size: 9px; line-height: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.activation-badge[data-kind=timer], .activation-badge[data-kind=timeout] { background: #fff1d7; color: #80530d; }
.activation-badge[data-kind=pull] { background: #f1eafa; color: #624587; }
button.activation-badge:hover, .handler-button:hover { text-decoration: underline; }
.activation-arrows { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.activation-arrows > path { fill: none; stroke-width: 1.5; pointer-events: stroke; }
.activation-arrows .message { stroke: #4770bd; }
.activation-arrows .timeout { stroke: #b48222; stroke-dasharray: 4 2; }
</style>
