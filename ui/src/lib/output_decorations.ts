import type { ModuleOutput, ModuleType } from '../data/types'
import type { ModuleOutputGroups } from './module_outputs'

export interface LayeredOutputRow {
  outputs: ModuleOutput[]
  wide: boolean
}

/** Places original and error first, then lays out the remaining outputs in order. */
export function layered_output_rows(
  { original_output, dynamic_outputs, fixed_outputs }: ModuleOutputGroups,
  outputs_from: ModuleType['outputs_from'],
): LayeredOutputRow[] | null {
  if (!original_output && !outputs_from) return null

  const outputs = [...dynamic_outputs, ...fixed_outputs]
  const error_output = outputs.find(output => output.id === 'error')
  const remaining_outputs = outputs.filter(output => output.id !== 'error')
  const first_outputs = [original_output, error_output].filter(output => output != null)
  const rows: LayeredOutputRow[] = []
  if (first_outputs.length) rows.push({ outputs: first_outputs, wide: false })
  if (remaining_outputs.length === 1) return [...rows, { outputs: remaining_outputs, wide: true }]
  for (let index = 0; index < remaining_outputs.length; index += 2) {
    rows.push({ outputs: remaining_outputs.slice(index, index + 2), wide: false })
  }
  return rows
}
