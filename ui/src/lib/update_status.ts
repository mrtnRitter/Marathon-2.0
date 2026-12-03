import type { UpdateStatus } from '../data/types'

type PendingUpdate = NonNullable<UpdateStatus['pending']>
type LastUpdateResult = NonNullable<UpdateStatus['last_result']>

export function pending_update_text(pending: PendingUpdate | null): string | null {
  if (!pending) return null
  if (pending.state === 'waiting') return `Update ${pending.version} wartet auf laufende Jobs des Server-Workers`
  return `Update ${pending.version} wird installiert – Marathon startet neu`
}

export function last_update_text(result: LastUpdateResult | null, format_time: (iso: string) => string): string | null {
  if (!result) return null
  return `Letztes Update: ${result.message} (${format_time(result.finished_at)})`
}
