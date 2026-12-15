import { useEffect, useRef, useState } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import { Icon } from '../../components/Icon'
import { SlidePanel } from '../../components/SlidePanel'
import { check_file_server } from '../../data/api'
import type { FileServerCheckResult, FileServerSettings, FileServerSettingsInput } from '../../data/types'

interface Props {
  open: boolean
  server: FileServerSettings | null
  on_close: () => void
  on_save: (entry: FileServerSettingsInput, original_address: string | null) => Promise<void>
}

export function FileServerPanel({ open, server, on_close, on_save }: Props) {
  const [name, set_name] = useState('')
  const [address, set_address] = useState('')
  const [username, set_username] = useState('')
  const [password, set_password] = useState('')
  const [clear_password, set_clear_password] = useState(false)
  const [show_password, set_show_password] = useState(false)
  const [check_result, set_check_result] = useState<FileServerCheckResult | 'pending' | null>(null)
  const [saving, set_saving] = useState(false)
  const [save_error, set_save_error] = useState<string | null>(null)
  const check_run = useRef(0)

  useEffect(() => {
    if (!open) return
    set_name(server?.name ?? '')
    set_address(server?.address ?? '')
    set_username(server?.username ?? '')
    set_password('')
    set_clear_password(false)
    set_show_password(false)
    set_check_result(null)
    set_save_error(null)
  }, [open, server])

  useEffect(() => {
    const run = ++check_run.current
    const controller = new AbortController()
    set_check_result(null)
    if (!open || address.trim() === '') {
      set_check_result(null)
      return () => {
        if (check_run.current === run) check_run.current++
      }
    }

    const timer = window.setTimeout(() => {
      set_check_result('pending')
      void check_file_server({
        address,
        username,
        password: password === '' ? null : password,
        stored_address: server?.address ?? null,
      }, controller.signal).then(result => {
        if (check_run.current === run) set_check_result(result)
      }).catch(() => {
        if (check_run.current === run) set_check_result({ reachable: false, detail: 'Prüfung fehlgeschlagen' })
      })
    }, 800)

    return () => {
      window.clearTimeout(timer)
      controller.abort()
      if (check_run.current === run) check_run.current++
    }
  }, [open, address, username, password, server?.address])

  const save = async () => {
    set_saving(true)
    set_save_error(null)
    const entry: FileServerSettingsInput = {
      name: name.trim(),
      address: address.trim(),
      username: username.trim(),
      ...(clear_password ? { password: '' } : password !== '' ? { password } : {}),
    }
    try {
      await on_save(entry, server?.address ?? null)
    } catch (error) {
      set_save_error(error instanceof Error ? error.message : 'Speichern fehlgeschlagen')
    } finally {
      set_saving(false)
    }
  }

  const check_color = check_result === 'pending' || check_result === null
    ? 'var(--text-muted)'
    : check_result.reachable ? 'var(--status-done)' : 'var(--status-failed)'

  return (
    <SlidePanel open={open} title={server ? 'Dateiserver bearbeiten' : 'Dateiserver hinzufügen'} icon="server" on_close={on_close} actions={[
      { label: 'Abbrechen', icon: 'close', on_click: on_close },
      { label: 'Speichern', icon: 'save', primary: true, on_click: () => { void save() }, disabled: saving || name.trim() === '' || address.trim() === '' },
    ]}>
      <div className="form-field">
        <label className="form-field-label" htmlFor="file-server-name">Name</label>
        <div className="form-field-control"><input id="file-server-name" className="input" type="text" value={name} onChange={event => { set_name(event.target.value); set_save_error(null) }} /></div>
      </div>
      <div className="form-field">
        <label className="form-field-label" htmlFor="file-server-address">Adresse</label>
        <div className="form-field-control"><input id="file-server-address" className="input" type="text" placeholder="IP oder Rechnername" value={address} onChange={event => { set_address(event.target.value); set_save_error(null) }} /></div>
      </div>
      <div className="form-field">
        <label className="form-field-label" htmlFor="file-server-username">Benutzername</label>
        <div className="form-field-control"><input id="file-server-username" className="input" type="text" value={username} onChange={event => { set_username(event.target.value); set_save_error(null) }} /></div>
      </div>
      <div className="form-field">
        <label className="form-field-label" htmlFor="file-server-password">Passwort</label>
        <div className="form-field-control" style={{ display: 'flex', gap: 'var(--space-2)' }}>
          <input id="file-server-password" className="input" style={{ flex: 1, minWidth: 0 }} type={show_password ? 'text' : 'password'} autoComplete="new-password" placeholder={server?.has_password && !clear_password ? 'gespeichert' : undefined} value={password} onChange={event => { set_password(event.target.value); set_clear_password(false); set_save_error(null) }} />
          <button type="button" className="button" aria-label={show_password ? 'Passwort verbergen' : 'Passwort anzeigen'} aria-pressed={show_password} onClick={() => set_show_password(value => !value)}>{show_password ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}</button>
        </div>
        {server?.has_password && <button type="button" className="button" style={{ marginTop: 'var(--space-2)' }} onClick={() => { set_password(''); set_clear_password(true); set_save_error(null) }}>Passwort löschen</button>}
      </div>
      {check_result === 'pending' && <div role="status" style={{ color: check_color }}>Wird geprüft …</div>}
      {check_result && check_result !== 'pending' && <div role="status" style={{ color: check_color }}><Icon name={check_result.reachable ? 'check' : 'close'} /> {check_result.reachable ? 'Erreichbar' : 'Nicht erreichbar'} · {check_result.detail}</div>}
      {save_error && <div role="alert" className="text-error">{save_error}</div>}
    </SlidePanel>
  )
}
