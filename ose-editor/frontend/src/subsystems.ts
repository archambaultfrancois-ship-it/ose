export type PortDirection = 'inputs' | 'outputs'
export type PortStep = { endpoint: string; owner: string; port: string; kind: 'component' | 'subsystem' }

/** Follow authored interface aliases one instance at a time. */
export function tracePort(project: any, endpoint: string, direction: PortDirection): PortStep[] {
  const steps: PortStep[] = [], visited = new Set<string>()
  let modelKey = project.model
  while (modelKey && !visited.has(modelKey)) {
    visited.add(modelKey)
    const document = project.documents[modelKey]
    if (!document || document.stale || document.value?.version !== 2 || typeof endpoint !== 'string') break
    const [owner, port, extra] = endpoint.split('.')
    if (!owner || !port || extra !== undefined) break
    if (document.value.components?.[owner]?.[direction]?.[port]) {
      steps.push({ endpoint, owner, port, kind: 'component' })
      break
    }
    if (!document.value.subsystems?.[owner]) break
    steps.push({ endpoint, owner, port, kind: 'subsystem' })
    const instance = project.subsystems?.[modelKey]?.[owner]
    if (!instance) break
    const definition = project.documents[instance.definition]
    if (!definition || definition.stale) break
    endpoint = definition.value?.interface?.[direction]?.[port]?.[direction === 'inputs' ? 'to' : 'from']
    modelKey = instance.model
  }
  return steps
}

/** A graph projection of public interfaces; source model documents stay unchanged. */
export function graphModel(project: any): any {
  const model = project?.documents?.[project.model]?.value
  if (!model) return model
  const schemas = project.schema_contexts?.[project.model] || {}
  const component = (raw: any) => ({ ...raw, ...Object.fromEntries(['inputs', 'outputs'].map(direction => [direction,
    Object.fromEntries(Object.entries(raw[direction] || {}).map(([name, value]: any) => [name,
      { ...value, ...(value.kind !== 'timer' ? { schema: schemas[value.schema || model.schemas] || value.schema || model.schemas } : {}) }]))])) })
  const components = Object.fromEntries(Object.entries(model.components || {}).map(([name, raw]) => [name, component(raw)]))
  for (const name of Object.keys(model.subsystems || {})) {
    if (components[name]) continue
    const definition = project.subsystems?.[project.model]?.[name]
    components[name] = { inputs: definition?.inputs || {}, outputs: definition?.outputs || {}, _subsystem: definition || { unresolved: true } }
  }
  const external_topics = Object.fromEntries(Object.entries(model.external_topics || {}).map(([name, desc]: any) =>
    [name, { ...desc, schema: schemas[desc.schema || model.schemas] || desc.schema || model.schemas }]))
  return { ...model, components, external_topics, schemas: schemas[model.schemas] || model.schemas }
}
