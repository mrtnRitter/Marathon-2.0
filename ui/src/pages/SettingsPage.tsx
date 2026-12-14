import { useEffect, useRef, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { FormSection } from '../components/FormField'
import { Icon } from '../components/Icon'
import { PageHeader } from '../components/PageHeader'
import { SlidePanel } from '../components/SlidePanel'
import { notify } from '../components/Toast'
import { cancel_update, get_settings, get_smtp_settings, get_update, restart_server, save_settings, save_smtp_settings, send_smtp_test, upload_update } from '../data/api'
import type { FileServerSettings, Settings, SettingsInput, SmtpEncryption, SmtpSettingsInput, UpdateStatus } from '../data/types'
import { format_proxy_addresses, parse_proxy_addresses } from '../lib/proxy_settings'
import { can_add_server } from '../lib/file_servers'
import { build_file_server_settings } from '../lib/file_server_credentials'
import { use_auth_user } from '../data/auth'
import { BackupSection } from '../features/settings/BackupSection'
import { RestorePanel } from '../features/settings/RestorePanel'
import { use_backup } from '../features/settings/use_backup'
import { UpdatePanel } from '../features/settings/UpdatePanel'
import type { ToolbarAction } from '../components/Toolbar'
import './SettingsPage.css'


type FileServerRow = FileServerSettings & { key: number; password: string; clear_password: boolean }

export function SettingsPage() {
  const user = use_auth_user()
  const location = useLocation()
  const server_row_key = useRef(0)
  const [servers, set_servers] = useState<FileServerRow[]>([])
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

  useEffect(() => {
    let active = true
    const load_settings = async () => {
      try {
        const [settings, smtp_settings] = await Promise.all([get_settings(), get_smtp_settings()])
        if (active) {
          set_servers(settings.folder_dialog.servers.map(server => ({ ...server, key: server_row_key.current++, password: '', clear_password: false })))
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

  useEffect(() => {
    if (loading || !location.hash) return
    document.getElementById(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView({ block: 'start' })
  }, [loading, location.hash])

  const is_admin = user?.role === 'admin'
  const backup = use_backup(is_admin)
  const disabled = loading || saving || (is_admin && (backup.loading || backup.saving))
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

  const save = async () => {
    set_saving(true)
    try {
      const input: SettingsInput = {
        folder_dialog: { servers: build_file_server_settings(servers) },
        proxy: { public_url, builtin, trusted_proxies: parse_proxy_addresses(trusted_text) },
        auth: { allowed_domains: parse_proxy_addresses(allowed_domains_text) },
      }
      const settings: Settings = await save_settings(input)
      set_servers(settings.folder_dialog.servers.map(server => ({ ...server, key: server_row_key.current++, password: '', clear_password: false })))
      const smtp_settings = await save_smtp_settings({
        host: smtp_host,
        port: smtp_port,
        username: smtp_username,
        encryption: smtp_encryption,
        from_address: smtp_from_address,
        from_name: smtp_from_name,
        password: smtp_password === '' ? null : smtp_password,
      } satisfies SmtpSettingsInput)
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
      notify('Gespeichert')
    } catch {
      // The request already reports errors.
    } finally {
      set_saving(false)
    }
  }

  const actions: ToolbarAction[] = []
  if (is_admin) actions.push(
    { label: 'Jetzt sichern', icon: 'save', title: backup.disabled_reason ?? undefined, on_click: () => { void backup.start_backup() }, disabled: disabled || backup.backup_running || backup.disabled_reason !== null },
    { label: 'Backup einspielen', icon: 'upload', on_click: () => set_restore_panel_open(true), disabled: disabled || backup.backup_running },
    { label: 'Update einspielen', icon: 'upload', on_click: () => set_update_panel_open(true) },
  )
  actions.push(
    { label: 'Server neu starten', icon: 'server', on_click: () => set_restart_panel_open(true), disabled },
    { label: 'Speichern', icon: 'save', primary: true, on_click: () => { void save() }, disabled },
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
              {servers.length > 0 && <>
                <div className="settings-server-grid settings-server-header" aria-hidden="true">
                  <span>Name</span>
                  <span>Adresse</span>
                  <span>Benutzername</span>
                  <span>Passwort</span>
                  <span />
                </div>
                {servers.map((server, index) => <div className="settings-server-grid" key={server.key}>
                  <input
                    className="input"
                    type="text"
                    aria-label="Name"
                    value={server.name}
                    disabled={disabled}
                    onChange={event => set_servers(rows => rows.map((row, row_index) => row_index === index ? { ...row, name: event.target.value } : row))}
                  />
                  <input
                    className="input"
                    type="text"
                    aria-label="Adresse"
                    placeholder="z. B. 192.168.1.10"
                    value={server.address}
                    disabled={disabled}
                    onChange={event => set_servers(rows => rows.map((row, row_index) => row_index === index ? { ...row, address: event.target.value } : row))}
                  />
                  <input
                    className="input"
                    type="text"
                    aria-label="Benutzername"
                    value={server.username}
                    disabled={disabled}
                    onChange={event => set_servers(rows => rows.map((row, row_index) => row_index === index ? { ...row, username: event.target.value } : row))}
                  />
                  <div className="settings-server-password">
                    <input
                      className="input"
                      type="password"
                      aria-label="Passwort"
                      autoComplete="new-password"
                      placeholder={server.has_password && !server.clear_password ? 'gespeichert' : undefined}
                      value={server.password}
                      disabled={disabled}
                      onChange={event => set_servers(rows => rows.map((row, row_index) => row_index === index ? { ...row, password: event.target.value, clear_password: false } : row))}
                    />
                    <button
                      type="button"
                      className="button"
                      disabled={disabled || !server.has_password || server.clear_password}
                      onClick={() => set_servers(rows => rows.map((row, row_index) => row_index === index ? { ...row, password: '', clear_password: true } : row))}
                    >Passwort löschen</button>
                  </div>
                  <button
                    type="button"
                    className="button"
                    disabled={disabled}
                    onClick={() => set_servers(rows => rows.filter((_, row_index) => row_index !== index))}
                  >Entfernen</button>
                </div>)}
              </>}
              <button
                type="button"
                className="button"
                disabled={disabled || !can_add_server(servers.length)}
                onClick={() => set_servers(rows => [...rows, { key: server_row_key.current++, name: '', address: '', username: '', has_password: false, password: '', clear_password: false }])}
              ><Icon name="plus" /> Dateiserver hinzufügen</button>
              <div className="form-field-help">Server, deren Freigaben der Datei-Dialog zeigt. Im Dialog erscheint nur der Name. Zugangsdaten gelten für Windows-Server und -Worker.</div>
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
                  <button
                    type="button"
                    className="button"
                    disabled={disabled || sending_test || !test_address.trim()}
                    onClick={() => { void send_test_mail() }}
                  >Testmail senden</button>
                  <p className="form-field-help">Verwendet die gespeicherten Einstellungen</p>
                </div>
              </div>
            </FormSection>
            {is_admin && <BackupSection backup={backup} disabled={disabled} />}
          </div>
        </div>
      </div>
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
