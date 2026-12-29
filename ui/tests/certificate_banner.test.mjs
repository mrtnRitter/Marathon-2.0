import assert from 'node:assert/strict'
import test from 'node:test'
import { certificate_banner } from '../src/lib/certificate_banner.ts'

const warning_text = frist => `Das Zertifikat für den Mailversand über Microsoft 365 läuft ${frist} ab und muss erneuert werden, da sonst der Mailversand und damit die Anmeldung per E-Mail nicht mehr funktioniert.`
const expired_text = 'Das Zertifikat für den Mailversand über Microsoft 365 ist abgelaufen. Deshalb funktionieren der Mailversand und die Anmeldung per E-Mail nicht mehr. Erneuere das Zertifikat oder ändere die Versandart.'

test('certificate_banner distinguishes missing, invalid, warning, and expired dates', () => {
  const now = new Date(2024, 0, 1, 12)
  const at = (day, hour = 12) => new Date(2024, 0, day, hour).toISOString()
  assert.equal(certificate_banner(null, now), null)
  assert.equal(certificate_banner('not-a-date', now), null)
  assert.deepEqual(certificate_banner(at(11), now), { kind: 'warning', text: warning_text('in 10 Tagen') })
  assert.deepEqual(certificate_banner(at(2), now), { kind: 'warning', text: warning_text('in 1 Tag') })
  assert.deepEqual(certificate_banner(at(1, 23), new Date(2024, 0, 1, 12)), { kind: 'warning', text: warning_text('heute') })
  assert.deepEqual(certificate_banner(at(1), new Date(2024, 0, 1, 12)), { kind: 'expired', text: expired_text })
  assert.deepEqual(certificate_banner(at(1), new Date(2024, 0, 1, 13)), { kind: 'expired', text: expired_text })
})
