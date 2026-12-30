import type { InvitationResult } from '../data/types'

export function invitation_message(result: InvitationResult): string {
  const invited_count = result.invited.length
  const invited_message = invited_count === 1
    ? 'Einladung gesendet'
    : invited_count > 1
      ? `${invited_count} Einladungen gesendet`
      : ''
  const existing_message = result.existing.join(', ')

  if (invited_message && existing_message) return `${invited_message} – schon Nutzer: ${existing_message}`
  if (invited_message) return invited_message
  if (existing_message) return `Schon Nutzer: ${existing_message}`
  return ''
}
