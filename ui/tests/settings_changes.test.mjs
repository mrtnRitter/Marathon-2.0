import assert from 'node:assert/strict'
import test from 'node:test'
import { settings_changed } from '../src/lib/settings_changes.ts'

const baseline = {
  settings: {
    folder_dialog: { servers: [{ name: 'Media', address: '//fileserver/media', username: 'worker' }] },
    proxy: { public_url: 'https://marathon.example', builtin: true, trusted_proxies: [] },
    auth: { allowed_domains: ['example.com'] },
  },
  smtp: {
    host: 'smtp.example.com', port: 587, username: 'mailer', encryption: 'starttls',
    from_address: 'marathon@example.com', from_name: 'Marathon',
  },
  mail_method: 'smtp',
  microsoft365: { tenant_id: 'tenant', client_id: 'client' },
  smtp_password: '',
}

function copy_draft() {
  return structuredClone(baseline)
}

test('settings_changed is false when all settings match the baseline', () => {
  assert.equal(settings_changed(copy_draft(), baseline), false)
})

test('settings_changed is true when one saved setting changes', () => {
  const current = copy_draft()
  current.settings.proxy.public_url = 'https://new.example'
  assert.equal(settings_changed(current, baseline), true)
})

test('settings_changed is false after a change is reverted', () => {
  const current = copy_draft()
  current.mail_method = 'microsoft365'
  current.mail_method = baseline.mail_method
  assert.equal(settings_changed(current, baseline), false)
})

test('settings_changed is true when an SMTP password is entered', () => {
  const current = copy_draft()
  current.smtp_password = 'new-secret'
  assert.equal(settings_changed(current, baseline), true)
})
