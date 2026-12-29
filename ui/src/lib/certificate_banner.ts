// @ts-expect-error Node tests require the explicit TypeScript extension.
import { days_until_purge } from './trash.ts'

const warning_text = (frist: string): string =>
  `Das Zertifikat für den Mailversand über Microsoft 365 läuft ${frist} ab und muss erneuert werden, da sonst der Mailversand und damit die Anmeldung per E-Mail nicht mehr funktioniert.`

const expired_text = 'Das Zertifikat für den Mailversand über Microsoft 365 ist abgelaufen. Deshalb funktionieren der Mailversand und die Anmeldung per E-Mail nicht mehr. Erneuere das Zertifikat oder ändere die Versandart.'

export function certificate_banner(expires_at: string | null, now: Date): { kind: 'warning' | 'expired'; text: string } | null {
  if (expires_at === null) return null
  const expiration = new Date(expires_at)
  if (Number.isNaN(expiration.getTime())) return null
  if (now >= expiration) return { kind: 'expired', text: expired_text }
  const frist = days_until_purge(expires_at, now)
  if (!frist) return null
  return { kind: 'warning', text: warning_text(frist === 'heute' ? frist : `in ${frist}`) }
}
