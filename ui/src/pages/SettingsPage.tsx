import { useEffect, useRef, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { FormSection } from '../components/FormField'
import { ConfirmDialog } from '../components/ConfirmDialog'
import { Button } from '../components/Button'
import { PageHeader } from '../components/PageHeader'
import { StatusBadge } from '../components/StatusBadge'
import { SlidePanel } from '../components/SlidePanel'
import { notify } from '../components/Toast'
import { refresh_notices } from '../data/notices'
import { cancel_update, check_file_server, disconnect_microsoft365, get_mail_settings, get_microsoft365_settings, get_settings, get_smtp_settings, get_update, microsoft365_connect_url, restart_server, save_mail_settings, save_microsoft365_settings, save_settings, save_smtp_settings, send_smtp_test, upload_update } from '../data/api'
import type { FileServerCheckResult, FileServerSettings, FileServerSettingsInput, MailMethod, Microsoft365Certificate, Microsoft365Settings, Settings, SettingsInput, SmtpEncryption, SmtpSettings, SmtpSettingsInput, UpdateStatus } from '../data/types'
import { format_proxy_addresses, parse_proxy_addresses } from '../lib/proxy_settings'
import { settings_changed } from '../lib/settings_changes'
import type { SettingsDraft } from '../lib/settings_changes'
import { can_add_server, file_server_status, remove_file_server, upsert_file_server } from '../lib/file_servers'
import { use_auth_user } from '../data/auth'
import { activate_microsoft365_certificate, delete_microsoft365_certificate, generate_microsoft365_certificate } from '../data/api'
import { certificate_delete_text, watch_popup as watch_microsoft365_popup } from '../lib/microsoft365'
import { FileServerPanel } from '../features/settings/FileServerPanel'
import { Microsoft365Fields } from '../features/settings/Microsoft365Fields'
import { BackupSection } from '../features/settings/BackupSection'
import { RestorePanel } from '../features/settings/RestorePanel'
import { use_backup } from '../features/settings/use_backup'
import { UpdatePanel } from '../features/settings/UpdatePanel'
import type { ToolbarAction } from '../components/Toolbar'
import './SettingsPage.css'


function create_settings_draft(settings: Settings, smtp_settings: SmtpSettings, mail_method: MailMethod, microsoft365_settings: Microsoft365Settings): SettingsDraft {
  return {
    settings: {
      folder_dialog: { servers: settings.folder_dialog.servers.map(({ name, address, username }) => ({ name, address, username })) },
      proxy: { public_url: settings.proxy.public_url, builtin: settings.proxy.builtin, trusted_proxies: [...settings.proxy.trusted_proxies] },
      auth: { allowed_domains: [...settings.auth.allowed_domains] },
    },
    smtp: {
      host: smtp_settings.host,
      port: smtp_settings.port,
      username: smtp_settings.username,
      encryption: smtp_settings.encryption,
      from_address: smtp_settings.from_address,
      from_name: smtp_settings.from_name,
    },
    mail_method,
    microsoft365: { tenant_id: microsoft365_settings.tenant_id, client_id: microsoft365_settings.client_id },
    smtp_password: '',
  }
}

export function SettingsPage() {
  const user = use_auth_user()
  const location = useLocation()
  const [servers, set_servers] = useState<FileServerSettings[]>([])
  const [file_server_checks, set_file_server_checks] = useState<Record<string, FileServerCheckResult | 'pending'>>({})
  const [server_dialog, set_server_dialog] = useState<{ server: FileServerSettings | null } | null>(null)
  const [server_to_remove, set_server_to_remove] = useState<FileServerSettings | null>(null)
  const [removing_server, set_removing_server] = useState(false)
  const server_check_run = useRef(0)
  const [public_url, set_public_url] = useState('')
  const [builtin, set_builtin] = useState(true)
  const [trusted_text, set_trusted_text] = useState('')
  const [allowed_domains_text, set_allowed_domains_text] = useState('')
  const [smtp_host, set_smtp_host] = useState('')
  const [smtp_port, set_smtp_port] = useState(587)
  const [smtp_username, set_smtp_username] = useState('')
  const [smtp_encryption, set_smtp_encryption] = useState<SmtpEncryption>('starttls')
  const [smtp_from_address, set_smtp_from_address] = useState('')
  const [smtp_from_name, set_smtp_from_name] = useState('')
  const [smtp_password, set_smtp_password] = useState('')
  const [smtp_password_set, set_smtp_password_set] = useState(false)
  const [mail_method, set_mail_method] = useState<MailMethod>('smtp')
  const [microsoft365_settings, set_microsoft365_settings] = useState<Microsoft365Settings>({ tenant_id: '', client_id: '', redirect_uri: '', account: '', connected: false, error: null, certificate: null, pending_certificate: null })
  const [microsoft365_tenant_id, set_microsoft365_tenant_id] = useState('')
  const [microsoft365_client_id, set_microsoft365_client_id] = useState('')
  const [microsoft365_certificate_years, set_microsoft365_certificate_years] = useState<1 | 2 | 3>(1)
  const [microsoft365_certificate_selection_open, set_microsoft365_certificate_selection_open] = useState(false)
  const [microsoft365_certificate_to_remove, set_microsoft365_certificate_to_remove] = useState<{ certificate: Microsoft365Certificate; slot: 'active' | 'pending' } | null>(null)
  const [microsoft365_certificate_busy, set_microsoft365_certificate_busy] = useState(false)
  const microsoft365_popup_watcher = useRef<(() => void) | null>(null)
  const microsoft365_popup_run = useRef(0)
  const settings_page_active = useRef(true)
  const [test_address, set_test_address] = useState('')
  const [sending_test, set_sending_test] = useState(false)
  const test_address_initialized = useRef(false)
  const update_upload_controller = useRef<AbortController | null>(null)
  const update_upload_run = useRef(0)
  const [update_panel_open, set_update_panel_open] = useState(false)
  const [restore_panel_open, set_restore_panel_open] = useState(false)
  const [restart_panel_open, set_restart_panel_open] = useState(false)
  const update_was_pending = useRef(false)
  const update_poll_in_flight = useRef(false)
  const [update_status, set_update_status] = useState<UpdateStatus | null>(null)
  const [update_loading, set_update_loading] = useState(true)
  const [update_uploading, set_update_uploading] = useState(false)
  const [update_poll_error, set_update_poll_error] = useState(false)
  const [loading, set_loading] = useState(true)
  const [saving, set_saving] = useState(false)
  const [settings_baseline, set_settings_baseline] = useState<SettingsDraft | null>(null)

  useEffect(() => {
    let active = true
    const load_settings = async () => {
      try {
        const [settings, smtp_settings, mail_settings, microsoft365_settings] = await Promise.all([get_settings(), get_smtp_settings(), get_mail_settings(), get_microsoft365_settings()])
        if (active) {
          set_servers(settings.folder_dialog.servers)
          set_public_url(settings.proxy.public_url)
          set_builtin(settings.proxy.builtin)
          set_trusted_text(format_proxy_addresses(settings.proxy.trusted_proxies))
          set_allowed_domains_text(format_proxy_addresses(settings.auth.allowed_domains))
          set_smtp_host(smtp_settings.host)
          set_smtp_port(smtp_settings.port)
          set_smtp_username(smtp_settings.username)
          set_smtp_encryption(smtp_settings.encryption)
          set_smtp_from_address(smtp_settings.from_address)
          set_smtp_from_name(smtp_settings.from_name)
          set_smtp_password_set(smtp_settings.password_set)
          set_mail_method(mail_settings.method)
          apply_microsoft365_settings(microsoft365_settings)
          set_settings_baseline(create_settings_draft(settings, smtp_settings, mail_settings.method, microsoft365_settings))
        }
      } catch {
        // The request already reports errors.
      } finally {
        if (active) {
          if (!test_address_initialized.current) {
            set_test_address(user?.email ?? '')
            test_address_initialized.current = true
          }
          set_loading(false)
        }
      }
    }
    void load_settings()
    return () => { active = false }
  }, [])

  const apply_microsoft365_settings = (settings: Microsoft365Settings) => {
    set_microsoft365_settings(settings)
    set_microsoft365_tenant_id(settings.tenant_id)
    set_microsoft365_client_id(settings.client_id)
  }

  useEffect(() => {
    settings_page_active.current = true
    return () => {
      settings_page_active.current = false
      microsoft365_popup_run.current++
      microsoft365_popup_watcher.current?.()
      microsoft365_popup_watcher.current = null
    }
  }, [])

  useEffect(() => {
    const run = ++server_check_run.current
    if (servers.length === 0) {
      set_file_server_checks({})
      return () => {
        if (server_check_run.current === run) server_check_run.current++
      }
    }

    set_file_server_checks(Object.fromEntries(servers.map(server => [server.address, 'pending'])))
    const controller = new AbortController()
    const checks = servers.map(async server => ({
      address: server.address,
      result: await check_file_server({
        address: server.address,
        username: server.username,
        password: null,
        stored_address: server.address,
      }, controller.signal),
    }))
    void Promise.all(checks).then(results => {
      if (server_check_run.current !== run) return
      set_file_server_checks(Object.fromEntries(results.map(({ address, result }) => [address, result])))
    }).catch(() => {
      if (server_check_run.current !== run) return
      set_file_server_checks(Object.fromEntries(servers.map(server => [server.address, { reachable: false, detail: 'Prüfung fehlgeschlagen' }])))
    })

    return () => {
      controller.abort()
      if (server_check_run.current === run) server_check_run.current++
    }
  }, [servers])

  useEffect(() => {
    if (loading || !location.hash) return
    document.getElementById(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView({ block: 'start' })
  }, [loading, location.hash])

  const is_admin = user?.role === 'admin'
  const backup = use_backup(is_admin)
  const disabled = loading || saving || (is_admin && (backup.loading || backup.saving))
  const current_draft: SettingsDraft = {
    settings: {
      folder_dialog: { servers: servers.map(({ name, address, username }) => ({ name, address, username })) },
      proxy: { public_url, builtin, trusted_proxies: parse_proxy_addresses(trusted_text) },
      auth: { allowed_domains: parse_proxy_addresses(allowed_domains_text) },
    },
    smtp: { host: smtp_host, port: smtp_port, username: smtp_username, encryption: smtp_encryption, from_address: smtp_from_address, from_name: smtp_from_name },
    mail_method,
    microsoft365: { tenant_id: microsoft365_tenant_id, client_id: microsoft365_client_id },
    smtp_password,
  }
  const changed = (settings_baseline !== null && settings_changed(current_draft, settings_baseline)) || (is_admin && backup.settings_changed)
  const update_pending = Boolean(update_status?.pending)

  useEffect(() => {
    if (!is_admin) return
    let active = true
    void get_update().then(status => {
      if (!active) return
      update_was_pending.current = status.pending !== null
      set_update_status(status)
    }).catch(() => {
      // The request already reports errors.
    }).finally(() => {
      if (active) set_update_loading(false)
    })
    return () => { active = false }
  }, [is_admin])

  useEffect(() => {
    if (!is_admin || (!update_pending && !(update_poll_error && update_was_pending.current))) return
    let active = true
    const poll_update = async () => {
      if (update_poll_in_flight.current) return
      update_poll_in_flight.current = true
      try {
        const status = await get_update(true)
        if (!active) return
        update_was_pending.current = status.pending !== null
        set_update_status(status)
        set_update_poll_error(false)
      } catch {
        if (active && update_was_pending.current) set_update_poll_error(true)
      } finally {
        update_poll_in_flight.current = false
      }
    }
    const interval_id = window.setInterval(() => { void poll_update() }, 2_000)
    return () => {
      active = false
      window.clearInterval(interval_id)
    }
  }, [is_admin, update_pending, update_poll_error])

  const cancel_upload = () => {
    const controller = update_upload_controller.current
    if (!controller) return
    update_upload_run.current += 1
    update_upload_controller.current = null
    controller.abort()
    set_update_uploading(false)
  }

  const choose_update_file = async (file: File) => {
    if (update_upload_controller.current || update_loading || update_pending) return
    const run = ++update_upload_run.current
    const controller = new AbortController()
    update_upload_controller.current = controller
    set_update_uploading(true)
    try {
      const status = await upload_update(file, controller.signal)
      if (run !== update_upload_run.current || controller.signal.aborted) return
      update_was_pending.current = status.pending !== null
      set_update_status(status)
      set_update_poll_error(false)
    } catch {
      // The API client already reports non-abort errors.
    } finally {
      if (run === update_upload_run.current) {
        update_upload_controller.current = null
        set_update_uploading(false)
      }
    }
  }

  const abort_update = async () => {
    try {
      const status = await cancel_update()
      update_was_pending.current = status.pending !== null
      set_update_status(status)
      set_update_poll_error(false)
    } catch {
      // The API client already reports errors.
    }
  }

  const send_test_mail = async () => {
    set_sending_test(true)
    try {
      const response = await send_smtp_test(test_address.trim())
      notify(response.detail)
    } catch {
      // The API client already reports the error.
    } finally {
      set_sending_test(false)
    }
  }

  const restart = async () => {
    try {
      await restart_server()
    } catch {
      // The API client already reports the error.
    }
  }

  const connect_microsoft365 = () => {
    microsoft365_popup_watcher.current?.()
    microsoft365_popup_watcher.current = null
    const run = ++microsoft365_popup_run.current
    const popup = window.open(microsoft365_connect_url, 'marathon-microsoft365', 'popup,width=520,height=720')
    if (popup === null) {
      notify('Popup wurde blockiert – bitte Popups für Marathon erlauben')
      return
    }
    microsoft365_popup_watcher.current = watch_microsoft365_popup(popup, () => {
      void get_microsoft365_settings().then(settings => {
        if (!settings_page_active.current || run !== microsoft365_popup_run.current) return
        apply_microsoft365_settings(settings)
        if (settings.connected && settings.error === null) notify('Microsoft 365 verbunden')
      }).catch(() => {
        // The API client already reports errors.
      })
    })
  }

  const disconnect_microsoft365_connection = async () => {
    try {
      await disconnect_microsoft365()
      const settings = await get_microsoft365_settings()
      if (settings_page_active.current) apply_microsoft365_settings(settings)
    } catch {
      // The API client already reports errors.
    }
  }

  const generate_certificate = async () => {
    set_microsoft365_certificate_busy(true)
    try {
      const settings = await generate_microsoft365_certificate(microsoft365_certificate_years)
      if (!settings_page_active.current) return
      set_microsoft365_settings(previous => ({
        ...previous,
        certificate: settings.certificate,
        pending_certificate: settings.pending_certificate,
      }))
      set_microsoft365_certificate_selection_open(false)
      notify('Zertifikat erzeugt')
      refresh_notices()
    } catch {
      // The API client already reports errors.
    } finally {
      if (settings_page_active.current) set_microsoft365_certificate_busy(false)
    }
  }

  const activate_certificate = async () => {
    set_microsoft365_certificate_busy(true)
    try {
      const settings = await activate_microsoft365_certificate()
      if (!settings_page_active.current) return
      set_microsoft365_settings(previous => ({
        ...previous,
        certificate: settings.certificate,
        pending_certificate: settings.pending_certificate,
      }))
      notify('Zertifikat aktiviert')
      refresh_notices()
    } catch {
      // The API client already reports errors.
    } finally {
      if (settings_page_active.current) set_microsoft365_certificate_busy(false)
    }
  }

  const delete_certificate = async () => {
    if (!microsoft365_certificate_to_remove) return
    set_microsoft365_certificate_busy(true)
    try {
      const settings = await delete_microsoft365_certificate(microsoft365_certificate_to_remove.slot)
      if (!settings_page_active.current) return
      set_microsoft365_settings(previous => ({
        ...previous,
        certificate: settings.certificate,
        pending_certificate: settings.pending_certificate,
      }))
      set_microsoft365_certificate_to_remove(null)
      notify('Zertifikat gelöscht')
      refresh_notices()
    } catch {
      // The API client already reports errors.
    } finally {
      if (settings_page_active.current) set_microsoft365_certificate_busy(false)
    }
  }

  const save = async () => {
    set_saving(true)
    try {
      const input: SettingsInput = {
        folder_dialog: { servers: servers.map(({ name, address, username }) => ({ name, address, username })) },
        proxy: { public_url, builtin, trusted_proxies: parse_proxy_addresses(trusted_text) },
        auth: { allowed_domains: parse_proxy_addresses(allowed_domains_text) },
      }
      const settings: Settings = await save_settings(input)
      set_servers(settings.folder_dialog.servers)
      const smtp_settings = await save_smtp_settings({
        host: smtp_host,
        port: smtp_port,
        username: smtp_username,
        encryption: smtp_encryption,
        from_address: smtp_from_address,
        from_name: smtp_from_name,
        password: smtp_password === '' ? null : smtp_password,
      } satisfies SmtpSettingsInput)
      const mail_settings = await save_mail_settings({ method: mail_method })
      const microsoft365_settings = await save_microsoft365_settings({
        tenant_id: microsoft365_tenant_id,
        client_id: microsoft365_client_id,
      })
      if (is_admin) await backup.save_settings()
      set_public_url(settings.proxy.public_url)
      set_builtin(settings.proxy.builtin)
      set_trusted_text(format_proxy_addresses(settings.proxy.trusted_proxies))
      set_allowed_domains_text(format_proxy_addresses(settings.auth.allowed_domains))
      set_smtp_host(smtp_settings.host)
      set_smtp_port(smtp_settings.port)
      set_smtp_username(smtp_settings.username)
      set_smtp_encryption(smtp_settings.encryption)
      set_smtp_from_address(smtp_settings.from_address)
      set_smtp_from_name(smtp_settings.from_name)
      set_smtp_password('')
      set_smtp_password_set(smtp_settings.password_set)
      set_mail_method(mail_settings.method)
      apply_microsoft365_settings(microsoft365_settings)
      set_settings_baseline(create_settings_draft(settings, smtp_settings, mail_settings.method, microsoft365_settings))
      notify('Gespeichert')
      refresh_notices()
    } catch {
      // The request already reports errors.
    } finally {
      set_saving(false)
    }
  }

  const persist_file_server_list = async (update: (current: FileServerSettingsInput[]) => FileServerSettingsInput[]) => {
    const current = await get_settings()
    const current_servers = current.folder_dialog.servers.map(({ name, address, username }) => ({ name, address, username }))
    const saved = await save_settings({
      folder_dialog: { servers: update(current_servers) },
      proxy: current.proxy,
      auth: current.auth,
    })
    set_servers(saved.folder_dialog.servers)
    set_settings_baseline(current => current ? {
      ...current,
      settings: {
        ...current.settings,
        folder_dialog: { servers: saved.folder_dialog.servers.map(({ name, address, username }) => ({ name, address, username })) },
      },
    } : current)
  }

  const save_file_server = async (entry: FileServerSettingsInput, original_address: string | null) => {
    await persist_file_server_list(current => upsert_file_server(current, original_address, entry))
    set_server_dialog(null)
    notify('Dateiserver gespeichert')
  }

  const remove_server = async () => {
    if (!server_to_remove) return
    set_removing_server(true)
    try {
      await persist_file_server_list(current => remove_file_server(current, server_to_remove.address))
      set_server_to_remove(null)
      notify('Dateiserver entfernt')
    } catch {
      // The API client already reports the error.
    } finally {
      set_removing_server(false)
    }
  }

  const actions: ToolbarAction[] = [
    { label: 'Speichern', icon: 'save', primary: true, on_click: () => { void save() }, disabled: disabled || !changed },
  ]
  if (is_admin) actions.push(
    { label: 'Backup erstellen', icon: 'archive', title: backup.disabled_reason ?? undefined, on_click: () => { void backup.start_backup() }, disabled: disabled || backup.backup_running || backup.disabled_reason !== null },
    { label: 'Backup einspielen', icon: 'archive-restore', on_click: () => set_restore_panel_open(true), disabled: disabled || backup.backup_running },
    { label: 'Update einspielen', icon: 'upload', on_click: () => set_update_panel_open(true) },
  )
  actions.push(
    { label: 'Server neu starten', icon: 'server', on_click: () => set_restart_panel_open(true), disabled },
  )



  useEffect(() => () => {
    update_upload_run.current += 1
    update_upload_controller.current?.abort()
    update_upload_controller.current = null
  }, [])

  return (
    <>
      <PageHeader title="Einstellungen" actions={actions} />
      <div className="page-content">
        <div className="panel settings-panel" aria-busy={disabled}>
          <div className="panel-body">
            <FormSection title="Dateiserver" id="dateiserver">
              <Button
                label="Dateiserver hinzufügen"
                icon="plus"
                size="md"
                disabled={disabled || !can_add_server(servers.length)}
                on_click={() => set_server_dialog({ server: null })}
              />
              <div className="settings-server-table-scroll">
                <table className="settings-server-table">
                  <thead>
                    <tr>
                      {['Name', 'Adresse', 'Status', 'Aktionen'].map(label => <th key={label}>{label}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {servers.length === 0
                      ? <tr><td colSpan={4}>Keine Dateiserver gespeichert.</td></tr>
                      : servers.map(server => {
                        const result = file_server_checks[server.address] ?? null
                        const status = file_server_status(result)
                        const color = status.tone === 'success' ? 'var(--status-done)' : status.tone === 'danger' ? 'var(--status-failed)' : 'var(--text-muted)'
                        const detail = result && result !== 'pending' && !result.reachable ? result.detail : undefined
                        return <tr key={server.address}>
                          <td>{server.name}</td>
                          <td>{server.address}</td>
                          <td title={detail}><StatusBadge meta={{ label: status.label, color }} /></td>
                          <td>
                            <div className="settings-server-actions">
                              <Button label="Bearbeiten" icon="pencil" icon_only size="sm" disabled={disabled || removing_server} on_click={() => set_server_dialog({ server })} />
                              <Button label="Entfernen" icon="trash" icon_only size="sm" disabled={disabled || removing_server} on_click={() => set_server_to_remove(server)} />
                            </div>
                          </td>
                        </tr>
                      })}
                  </tbody>
                </table>
              </div>
              <div className="form-field-help">Server, deren Freigaben der Datei-Dialog zeigt. Im Dialog erscheint nur der Name. Unter Linux braucht Marathon die Zugangsdaten, um die Freigaben einzuhängen.</div>
            </FormSection>
            <FormSection title="Proxy & HTTPS">
              <div className="form-field">
                <label htmlFor="settings-public-url" className="form-field-label">Öffentliche Adresse</label>
                <div className="form-field-control">
                  <input
                    id="settings-public-url"
                    className="input"
                    type="text"
                    value={public_url}
                    placeholder="https://marathon.example"
                    disabled={disabled}
                    onChange={event => set_public_url(event.target.value)}
                  />
                  <div className="form-field-help">Adresse, unter der Marathon erreichbar ist (nur https://, ohne Pfad)</div>
                </div>
              </div>
              <div className="form-field">
                <label htmlFor="settings-proxy-builtin" className="form-field-label">Proxy verwenden</label>
                <div className="form-field-control">
                  <label className="form-switch">
                    <input
                      id="settings-proxy-builtin"
                      type="checkbox"
                      checked={!builtin}
                      disabled={disabled}
                      onChange={event => set_builtin(!event.target.checked)}
                    />
                    <span className="form-switch-track" />
                  </label>
                </div>
              </div>
              <div className="form-field">
                <label htmlFor="settings-trusted-proxies" className="form-field-label">Proxy</label>
                <div className="form-field-control">
                  <input
                    id="settings-trusted-proxies"
                    className="input"
                    type="text"
                    value={trusted_text}
                    placeholder="0.0.0.0"
                    disabled={disabled || builtin}
                    onChange={event => set_trusted_text(event.target.value)}
                  />
                </div>
              </div>
              <div className="form-field-help">Änderungen in diesem Abschnitt gelten nach einem Neustart des Servers.</div>
            </FormSection>
            <FormSection title="Anmeldung">
              <div className="form-field">
                <label htmlFor="settings-allowed-domains" className="form-field-label">Erlaubte E-Mail-Domains</label>
                <div className="form-field-control">
                  <input
                    id="settings-allowed-domains"
                    className="input"
                    type="text"
                    value={allowed_domains_text}
                    placeholder="z. B. example.com"
                    disabled={disabled}
                    onChange={event => set_allowed_domains_text(event.target.value)}
                  />
                </div>
              </div>
            </FormSection>
            <FormSection title="Mailversand">
              <div className="form-field">
                <label htmlFor="settings-mail-method" className="form-field-label">Versandart</label>
                <div className="form-field-control">
                  <select
                    id="settings-mail-method"
                    className="input"
                    value={mail_method}
                    disabled={disabled}
                    onChange={event => set_mail_method(event.target.value as MailMethod)}
                  >
                    <option value="smtp">SMTP</option>
                    <option value="microsoft365">Microsoft 365</option>
                  </select>
                </div>
              </div>
              {mail_method === 'smtp' ? <>

              <div className="form-field">
                <label htmlFor="settings-smtp-host" className="form-field-label">SMTP-Server</label>
                <div className="form-field-control">
                  <input
                    id="settings-smtp-host"
                    className="input"
                    type="text"
                    value={smtp_host}
                    placeholder="z. B. smtp.office365.com"
                    disabled={disabled}
                    onChange={event => set_smtp_host(event.target.value)}
                  />
                </div>
              </div>
              <div className="form-field">
                <label htmlFor="settings-smtp-port" className="form-field-label">Port</label>
                <div className="form-field-control">
                  <input
                    id="settings-smtp-port"
                    className="input"
                    type="number"
                    value={smtp_port}
                    disabled={disabled}
                    onChange={event => set_smtp_port(Number(event.target.value))}
                  />
                </div>
              </div>
              <div className="form-field">
                <label htmlFor="settings-smtp-username" className="form-field-label">Benutzername</label>
                <div className="form-field-control">
                  <input
                    id="settings-smtp-username"
                    className="input"
                    type="text"
                    value={smtp_username}
                    placeholder="leer = ohne Anmeldung"
                    disabled={disabled}
                    onChange={event => set_smtp_username(event.target.value)}
                  />
                </div>
              </div>
              <div className="form-field">
                <label htmlFor="settings-smtp-encryption" className="form-field-label">Verschlüsselung</label>
                <div className="form-field-control">
                  <select
                    id="settings-smtp-encryption"
                    className="input"
                    value={smtp_encryption}
                    disabled={disabled}
                    onChange={event => set_smtp_encryption(event.target.value as SmtpEncryption)}
                  >
                    <option value="none">Keine</option>
                    <option value="starttls">STARTTLS</option>
                    <option value="tls">SSL/TLS</option>
                  </select>
                </div>
              </div>
              <div className="form-field">
                <label htmlFor="settings-smtp-from-address" className="form-field-label">Absenderadresse</label>
                <div className="form-field-control">
                  <input
                    id="settings-smtp-from-address"
                    className="input"
                    type="text"
                    value={smtp_from_address}
                    placeholder="z. B. marathon@example.com"
                    disabled={disabled}
                    onChange={event => set_smtp_from_address(event.target.value)}
                  />
                </div>
              </div>
              <div className="form-field">
                <label htmlFor="settings-smtp-from-name" className="form-field-label">Absendername</label>
                <div className="form-field-control">
                  <input
                    id="settings-smtp-from-name"
                    className="input"
                    type="text"
                    value={smtp_from_name}
                    disabled={disabled}
                    onChange={event => set_smtp_from_name(event.target.value)}
                  />
                </div>
              </div>
              <div className="form-field">
                <label htmlFor="settings-smtp-password" className="form-field-label">Passwort</label>
                <div className="form-field-control">
                  <input
                    id="settings-smtp-password"
                    className="input"
                    type="password"
                    autoComplete="new-password"
                    value={smtp_password}
                    placeholder={smtp_password_set ? 'Gespeichert – leer lassen, um es beizubehalten' : 'Nicht gesetzt'}
                    disabled={disabled}
                    onChange={event => set_smtp_password(event.target.value)}
                  />
                </div>
              </div>

              </> : (
                <Microsoft365Fields
                  settings={microsoft365_settings}
                  tenant_id={microsoft365_tenant_id}
                  client_id={microsoft365_client_id}
                  years={microsoft365_certificate_years}
                  on_tenant_id={set_microsoft365_tenant_id}
                  on_client_id={set_microsoft365_client_id}
                  on_years={set_microsoft365_certificate_years}
                  certificate_selection_open={microsoft365_certificate_selection_open}
                  on_open_certificate_selection={() => set_microsoft365_certificate_selection_open(true)}
                  on_cancel_certificate_selection={() => set_microsoft365_certificate_selection_open(false)}
                  disabled={disabled}
                  busy={microsoft365_certificate_busy}
                  on_generate={() => { void generate_certificate() }}
                  on_activate={() => { void activate_certificate() }}
                  on_delete={(certificate, slot) => set_microsoft365_certificate_to_remove({ certificate, slot })}
                  on_connect={connect_microsoft365}
                  on_disconnect={() => { void disconnect_microsoft365_connection() }}
                />
              )}
              <div className="form-field">
                <label htmlFor="settings-smtp-test-address" className="form-field-label">Testmail an</label>
                <div className="form-field-control">
                  <input
                    id="settings-smtp-test-address"
                    className="input"
                    type="email"
                    value={test_address}
                    disabled={disabled}
                    onChange={event => set_test_address(event.target.value)}
                  />
                </div>
              </div>
              <div className="form-field">
                <div className="form-field-control">
                  <Button
                    label="Testmail senden"
                    size="md"
                    disabled={disabled || sending_test || !test_address.trim()}
                    on_click={() => { void send_test_mail() }}
                  />
                  <p className="form-field-help">Verwendet die gespeicherten Einstellungen</p>
                </div>
              </div>
            </FormSection>
            {is_admin && <BackupSection backup={backup} disabled={disabled} />}
          </div>
        </div>
      </div>
      <FileServerPanel
        open={server_dialog !== null}
        server={server_dialog?.server ?? null}
        on_close={() => set_server_dialog(null)}
        on_save={save_file_server}
      />
      <ConfirmDialog
        open={microsoft365_certificate_to_remove !== null}
        title="Zertifikat löschen?"
        text={microsoft365_certificate_to_remove ? certificate_delete_text(microsoft365_certificate_to_remove.certificate, microsoft365_certificate_to_remove.slot) : ''}
        confirm_label="Löschen"
        danger
        busy={microsoft365_certificate_busy}
        on_confirm={() => { void delete_certificate() }}
        on_cancel={() => { if (!microsoft365_certificate_busy) set_microsoft365_certificate_to_remove(null) }}
      />
      <ConfirmDialog
        open={server_to_remove !== null}
        title="Dateiserver entfernen?"
        text={server_to_remove ? '„' + server_to_remove.name + '“ wird entfernt. Gespeicherte Zugangsdaten werden gelöscht.' : ''}
        confirm_label="Entfernen"
        danger
        busy={removing_server}
        on_confirm={() => { void remove_server() }}
        on_cancel={() => { if (!removing_server) set_server_to_remove(null) }}
      />
      <SlidePanel open={restart_panel_open} title="Server neu starten?" icon="server"
        on_close={() => set_restart_panel_open(false)} actions={[
          { label: 'Abbrechen', icon: 'close', on_click: () => set_restart_panel_open(false) },
          { label: 'Neu starten', icon: 'server', danger: true, on_click: () => { set_restart_panel_open(false); void restart() } },
        ]}>
        <p>Server jetzt neu starten? Laufende Jobs werden unterbrochen und neu verteilt.</p>
      </SlidePanel>
      {is_admin && <RestorePanel open={restore_panel_open} status={backup.status} disabled={disabled || backup.backup_running}
        on_status={backup.apply_restore_status} on_restore_start={backup.begin_restore} on_close={() => set_restore_panel_open(false)} />}
      {is_admin && <UpdatePanel open={update_panel_open} status={update_status} loading={update_loading}
        uploading={update_uploading} on_upload={file => { void choose_update_file(file) }} on_cancel_upload={cancel_upload}
        on_cancel_update={() => { void abort_update() }} on_close={() => set_update_panel_open(false)} />}
    </>
  )
}
