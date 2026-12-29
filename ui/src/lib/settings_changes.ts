import type { MailMethod, Microsoft365SettingsInput, SettingsInput, SmtpSettingsInput } from '../data/types'

export interface SettingsDraft {
  settings: SettingsInput
  smtp: Omit<SmtpSettingsInput, 'password'>
  mail_method: MailMethod
  microsoft365: Microsoft365SettingsInput
  smtp_password: string
}

function same_values(current: string[], baseline: string[]): boolean {
  return current.length === baseline.length && current.every((value, index) => value === baseline[index])
}

function same_servers(current: SettingsInput['folder_dialog']['servers'], baseline: SettingsInput['folder_dialog']['servers']): boolean {
  return current.length === baseline.length && current.every((server, index) => {
    const saved = baseline[index]
    return server.name === saved.name && server.address === saved.address && server.username === saved.username
  })
}

export function settings_changed(current: SettingsDraft, baseline: SettingsDraft): boolean {
  return current.smtp_password !== '' ||
    !same_servers(current.settings.folder_dialog.servers, baseline.settings.folder_dialog.servers) ||
    current.settings.proxy.public_url !== baseline.settings.proxy.public_url ||
    current.settings.proxy.builtin !== baseline.settings.proxy.builtin ||
    !same_values(current.settings.proxy.trusted_proxies, baseline.settings.proxy.trusted_proxies) ||
    !same_values(current.settings.auth.allowed_domains, baseline.settings.auth.allowed_domains) ||
    current.smtp.host !== baseline.smtp.host ||
    current.smtp.port !== baseline.smtp.port ||
    current.smtp.username !== baseline.smtp.username ||
    current.smtp.encryption !== baseline.smtp.encryption ||
    current.smtp.from_address !== baseline.smtp.from_address ||
    current.smtp.from_name !== baseline.smtp.from_name ||
    current.mail_method !== baseline.mail_method ||
    current.microsoft365.tenant_id !== baseline.microsoft365.tenant_id ||
    current.microsoft365.client_id !== baseline.microsoft365.client_id
}
