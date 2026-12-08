import type { FieldValue, ModuleOutput, ModuleType } from '../data/types'

export function module_outputs(module_type: ModuleType, settings: Record<string, FieldValue>): ModuleOutput[] {
  const outputs: ModuleOutput[] = []
  const seen_ids = new Set<string>()
  const fixed_ids = new Set(module_type.outputs.map(output => output.id))
  const outputs_from = module_type.outputs_from
  const rows = outputs_from ? settings[outputs_from.setting] : undefined

  if (outputs_from && Array.isArray(rows)) {
    for (const row of rows as Record<string, unknown>[]) {
      if (typeof row !== 'object' || row === null || Array.isArray(row)) continue
      const id = row.id
      if (typeof id !== 'string' || !id || fixed_ids.has(id) || seen_ids.has(id)) continue
      seen_ids.add(id)
      const label = row[outputs_from.label_key]
      outputs.push({
        id,
        label: typeof label === 'string' && label ? label : id,
        description: outputs_from.description,
      })
    }
  }

  for (const output of module_type.outputs) {
    if (typeof output.id !== 'string' || !output.id || seen_ids.has(output.id)) continue
    seen_ids.add(output.id)
    outputs.push({ ...output })
  }
  return outputs
}

export function new_row_id(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(4))
  return `r_${Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('')}`
}

export function prune_connections<T extends { source_module_id: string; source_output_id: string }>(
  connections: T[],
  module_id: string,
  output_ids: string[],
): T[] {
  const valid_output_ids = new Set(output_ids)
  return connections.filter(connection => connection.source_module_id !== module_id
    || valid_output_ids.has(connection.source_output_id))
}
