import type { ModuleOutput, ModuleType } from '../data/types'
import type { ModuleOutputGroups } from './module_outputs'

/** Arranges outputs in pairs; a lone output always occupies the left cell. */
export function layered_output_rows(
  { original_output, dynamic_outputs, fixed_outputs }: ModuleOutputGroups,
  outputs_from: ModuleType['outputs_from'],
): ModuleOutput[][] | null {
  if (!original_output && !outputs_from) return null

  const bottom_row = ['rejected', 'error'].flatMap(id => fixed_outputs.filter(output => output.id === id))
  const upper_outputs = [...dynamic_outputs, ...fixed_outputs.filter(output => !bottom_row.includes(output))]
  if (original_output) upper_outputs.unshift(original_output)
  const rows: ModuleOutput[][] = []
  for (let index = 0; index < upper_outputs.length; index += 2) rows.push(upper_outputs.slice(index, index + 2))
  if (bottom_row.length) rows.push(bottom_row)
  return rows
}
