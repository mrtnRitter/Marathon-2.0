import type { ActivityWindow } from '../data/types'
// @ts-expect-error Node's native TypeScript loader needs the explicit extension.
import { format_rate } from './module_progress.ts'

export type ActivityTab = 'jobs' | 'assets' | 'workers' | 'logs'
export type ActivityWindows = Record<ActivityTab, ActivityWindow>

export const activity_tabs: ActivityTab[] = ['jobs', 'assets', 'workers', 'logs']
export const activity_windows_key = 'marathon.module_activity.windows'
export const default_activity_windows: ActivityWindows = {
  jobs: 'start',
  assets: 'start',
  workers: 'start',
  logs: 'start',
}

export const activity_window_options: { value: ActivityWindow; label: string }[] = [
  { value: 'start', label: 'Seit Start' },
  { value: 'day', label: 'Letzter Tag' },
  { value: 'hour', label: 'Letzte Stunde' },
  { value: 'minute', label: 'Letzte Minute' },
]

export function parse_activity_windows(raw: string | null): ActivityWindows {
  let stored: unknown
  try {
    stored = raw === null ? null : JSON.parse(raw)
  } catch {
    stored = null
  }
  if (typeof stored !== 'object' || stored === null || Array.isArray(stored)) return { ...default_activity_windows }

  const values = stored as Record<string, unknown>
  return Object.fromEntries(activity_tabs.map(tab => {
    const value = values[tab]
    const is_valid = activity_window_options.some(option => option.value === value)
    return [tab, is_valid ? value : 'start']
  })) as ActivityWindows
}

export function activity_query(windows: ActivityWindows): string {
  const params = activity_tabs
    .filter(tab => windows[tab] !== 'start')
    .map(tab => `${tab}_window=${windows[tab]}`)
  return params.length ? `?${params.join('&')}` : ''
}

export function rate_cell(rate: number | null | undefined, unit: string | null | undefined): string {
  return format_rate(rate, unit) ?? '–'
}
