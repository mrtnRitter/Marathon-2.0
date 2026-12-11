import { useEffect, useRef, useState } from 'react'
import { FormSection } from '../../components/FormField'
import { notify } from '../../components/Toast'
import { get_health, get_prod_client, save_prod_client } from '../../data/api'
import type { ProdClientSettings } from '../../data/types'
import { prod_client_input, show_prod_client_section, uses_builtin_proxy } from '../../lib/prod_client_settings'

function error_message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export function ProdClientSection() {
  const [visible, set_visible] = useState(false)
  const [loading, set_loading] = useState(true)
  const [public_url, set_public_url] = useState('')
  const [root_ca_file, set_root_ca_file] = useState('')
  const [builtin_proxy, set_builtin_proxy] = useState(false)
  const [saving, set_saving] = useState(false)
  const [error, set_error] = useState('')
  const mounted = useRef(true)

  useEffect(() => {
    let active = true
    mounted.current = true
    const load = async () => {
      try {
        const health = await get_health()
        if (!active || !show_prod_client_section(health?.instance_role)) return
        set_visible(true)
        const settings = await get_prod_client()
        if (!active) return
        set_public_url(settings.public_url)
        set_root_ca_file(settings.root_ca_file)
        set_builtin_proxy(uses_builtin_proxy(settings))
      } catch (load_error) {
        if (active) set_error(error_message(load_error))
      } finally {
        if (active) set_loading(false)
      }
    }
    void load()
    return () => {
      active = false
      mounted.current = false
    }
  }, [])

  const change_public_url = (value: string) => {
    set_public_url(value)
    set_error('')
  }

  const change_builtin_proxy = (value: boolean) => {
    set_builtin_proxy(value)
    set_error('')
  }

  const change_root_ca_file = (value: string) => {
    set_root_ca_file(value)
    set_error('')
  }

  const save = async () => {
    set_saving(true)
    set_error('')
    try {
      const saved = await save_prod_client(prod_client_input(public_url, builtin_proxy, root_ca_file))
      if (!mounted.current) return
      const settings: ProdClientSettings = saved
      set_public_url(settings.public_url)
      set_root_ca_file(settings.root_ca_file)
      set_builtin_proxy(uses_builtin_proxy(settings))
      notify('Gespeichert')
    } catch (save_error) {
      if (mounted.current) set_error(error_message(save_error))
    } finally {
      if (mounted.current) set_saving(false)
    }
  }

  if (!visible) return null
  const disabled = loading || saving

  return (
    <FormSection title="Prod-Client">
      <div className="form-field">
        <label htmlFor="prod-client-public-url" className="form-field-label">Prod-Adresse</label>
        <div className="form-field-control">
          <input id="prod-client-public-url" className="input" type="text" placeholder="https://marathon.firma.de" value={public_url} disabled={disabled} onChange={event => change_public_url(event.target.value)} />
          <div className="form-field-help">Leer: kein Worker-Client im Update-Paket</div>
        </div>
      </div>
      <div className="form-field">
        <label htmlFor="prod-client-builtin-proxy" className="form-field-label">Prod nutzt den mitgelieferten Proxy</label>
        <div className="form-field-control">
          <label className="form-switch">
            <input id="prod-client-builtin-proxy" type="checkbox" checked={builtin_proxy} disabled={disabled} onChange={event => change_builtin_proxy(event.target.checked)} />
            <span className="form-switch-track" />
          </label>
        </div>
      </div>
      {builtin_proxy && <div className="form-field">
        <label htmlFor="prod-client-root-ca-file" className="form-field-label">Stammzertifikat von Prod</label>
        <div className="form-field-control">
          <input id="prod-client-root-ca-file" className="input" type="text" placeholder=".data/prod-root.crt" value={root_ca_file} disabled={disabled} onChange={event => change_root_ca_file(event.target.value)} />
          <div className="form-field-help">Ausgabe von „marathon root-ca“ in Prod</div>
        </div>
      </div>}
      {error && <p className="form-field-error" role="alert">{error}</p>}
      <button type="button" className="button button-primary" disabled={disabled} onClick={() => { void save() }}>Speichern</button>
      <p className="form-field-help">Gilt für das nächste Update-Paket.</p>
    </FormSection>
  )
}
