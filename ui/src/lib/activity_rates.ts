import type { ActivityWindow } from '../data/types'
// @ts-expect-error Node's native TypeScript loader needs the explicit extension.
import { format_rate } from './module_progress.ts'

export const activity_window_options: { value: ActivityWindow; label: string }[] = [
  { value: 'start', label: 'Seit Start' },
  { value: 'day', label: 'Tag' },
  { value: 'hour', label: 'Stunde' },
  { value: 'minute', label: 'Minute' },
]

export function rate_cell(rate: number | null | undefined, unit: string | null | undefined): string {
  return format_rate(rate, unit) ?? '–'
}
