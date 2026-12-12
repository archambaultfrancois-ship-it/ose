import { MarkerType } from '@vue-flow/core'
import { isNumber, LosslessNumber, stringify } from 'lossless-json'
import { topology, type LinkStyle } from './graph'

export const draftStyles = {
  added: { label: 'Added', mark: '+', color: '#187047' },
  modified: { label: 'Modified', mark: '~', color: '#6741a5' },
  removed: { label: 'Removed', mark: '−', color: '#a42e43' },
}
export type DraftChange = { kind: keyof typeof draftStyles; name: string; before: any; after: any }

export function draftJson(value: any) {
  if (value === undefined) return '—'
  return stringify(value, (_key, item) => {
    const number = item && typeof item === 'object' && '$number' in item ? item.$number : undefined
    return typeof number === 'string' && isNumber(number) ? new LosslessNumber(number) : item
  }, 2)
}

function equal(before: any, after: any): boolean {
  if (before === after) return true
  if (!before || !after || typeof before !== 'object' || typeof after !== 'object') return false
  if (Array.isArray(before) !== Array.isArray(after)) return false
  const keys = Object.keys(before)
  return keys.length === Object.keys(after).length && keys.every(key => Object.hasOwn(after, key) && equal(before[key], after[key]))
}

function change(name: string, before: any, after: any): DraftChange | undefined {
  if (equal(before, after)) return
  const kind = before === undefined ? 'added' : after === undefined ? 'removed' : 'modified'
  return { kind, name, before, after }
}

function join(draft: Record<string, any> = {}, saved: Record<string, any> = {}) {
  return { ...draft, ...Object.fromEntries(Object.entries(saved).filter(([name]) => !Object.hasOwn(draft, name))) }
}

function port(component: any, direction: 'inputs' | 'outputs', name: string) {
  const description = component?.[direction]?.[name]
  const target = component?._subsystem?.bindings?.[direction]?.[name]
  return target ? { ...description, target } : description
}

function nodeValue(model: any, name: string, external: boolean) {
  if (external) return model.external_topics?.[name]
  const component = model.components?.[name]
  const instance = component?._subsystem
  if (!instance) return component
  return { ...model.subsystems[name], inputs: component.inputs, outputs: component.outputs, bindings: instance.bindings }
}

export function draftTopology(draft: any, saved: any, workspace: any, labels: boolean, style: LinkStyle, activations: boolean) {
  const components = Object.fromEntries(Object.entries(join(draft.components, saved.components)).map(([name, component]) => [
    name, { ...component, inputs: join(draft.components?.[name]?.inputs, saved.components?.[name]?.inputs),
      outputs: join(draft.components?.[name]?.outputs, saved.components?.[name]?.outputs) },
  ]))
  const byId = (model: any) => Object.fromEntries((model.subscriptions || []).map((sub: any) => [sub.id, sub]))
  const currentLinks = byId(draft), formerLinks = byId(saved)
  const graph = topology({ ...draft, components, external_topics: join(draft.external_topics, saved.external_topics),
    subscriptions: Object.values(join(currentLinks, formerLinks)) }, { ...workspace, groups: {} }, labels, style, activations)
  const formerTargets = new Set((saved.subscriptions || []).map((sub: any) => sub.to))
  for (const node of graph.nodes) {
    const { name, kind } = node.data, external = kind === 'external'
    node.data.change = change(name, nodeValue(saved, name, external), nodeValue(draft, name, external))
    if (external) continue
    for (const direction of ['inputs', 'outputs'] as const) {
      for (const item of node.data[direction]) {
        item.change = change(item.endpoint, port(saved.components?.[name], direction, item.port),
          port(draft.components?.[name], direction, item.port))
        item.historicalHandle = direction === 'inputs' && formerTargets.has(item.endpoint)
      }
    }
  }
  for (const edge of graph.edges) {
    const item = change(edge.id, formerLinks[edge.id], currentLinks[edge.id])
    if (!item) continue
    const { mark, color, label } = draftStyles[item.kind]
    edge.data.change = item
    edge.ariaLabel = label + ' connection ' + edge.id
    edge.label = labels ? mark + ' ' + edge.id : mark
    edge.labelStyle = { fill: color }
    edge.markerEnd = { type: MarkerType.ArrowClosed, color }
    edge.style = { stroke: color, strokeWidth: 3, strokeDasharray: item.kind === 'removed' ? '6 4' : undefined }
  }
  return graph
}
