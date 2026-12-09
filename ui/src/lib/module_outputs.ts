import type { FieldValue, ModuleOutput, ModuleType } from '../data/types'

export interface ModuleOutputGroups {
  dynamic_outputs: ModuleOutput[]
  fixed_outputs: ModuleOutput[]
  original_output: ModuleOutput | null
  settings_output_count: number
}

interface ModuleOutputParts {
  dynamic_outputs: ModuleOutput[]
  fixed_outputs: ModuleOutput[]
}

function collect_module_output_parts(module_type: ModuleType, settings: Record<string, FieldValue>): ModuleOutputParts {
  const dynamic_outputs: ModuleOutput[] = []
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
      dynamic_outputs.push({
        id,
        label: typeof label === 'string' && label ? label : id,
        description: outputs_from.description,
      })
    }
  }

  const fixed_outputs: ModuleOutput[] = []
  for (const output of module_type.outputs) {
    if (typeof output.id !== 'string' || !output.id || seen_ids.has(output.id)) continue
    seen_ids.add(output.id)
    fixed_outputs.push({ ...output })
  }
  return { dynamic_outputs, fixed_outputs }
}

export function module_output_groups(module_type: ModuleType, settings: Record<string, FieldValue>): ModuleOutputGroups {
  const { dynamic_outputs: all_dynamic_outputs, fixed_outputs: all_fixed_outputs } = collect_module_output_parts(module_type, settings)
  const original_output = [...all_dynamic_outputs, ...all_fixed_outputs].find(output => output.id === 'original') ?? null
  return {
    dynamic_outputs: all_dynamic_outputs.filter(output => output.id !== 'original'),
    fixed_outputs: all_fixed_outputs.filter(output => output.id !== 'original'),
    original_output,
    settings_output_count: all_dynamic_outputs.length,
  }
}

export function module_outputs(module_type: ModuleType, settings: Record<string, FieldValue>): ModuleOutput[] {
  const { dynamic_outputs, fixed_outputs } = collect_module_output_parts(module_type, settings)
  return [...dynamic_outputs, ...fixed_outputs]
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
