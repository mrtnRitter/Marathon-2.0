import type { JSX } from 'react'
import { Button } from '../../components/Button'
import type { Microsoft365Certificate, Microsoft365Settings } from '../../data/types'
import { notify } from '../../components/Toast'
import {
  can_connect_microsoft365,
  certificate_text,
  certificate_year_options,
  microsoft365_connect_label,
  microsoft365_status_text,
} from '../../lib/microsoft365'
import { microsoft365_certificate_url } from '../../data/api'
import { copy_to_clipboard } from '../../lib/clipboard'

export function Microsoft365Fields(props: {
  settings: Microsoft365Settings
  tenant_id: string
  client_id: string
  years: 1 | 2 | 3
  certificate_selection_open: boolean
  on_tenant_id: (value: string) => void
  on_client_id: (value: string) => void
  on_years: (value: 1 | 2 | 3) => void
  on_open_certificate_selection: () => void
  on_cancel_certificate_selection: () => void
  on_generate: () => void
  on_activate: () => void
  on_delete: (certificate: Microsoft365Certificate, slot: 'active' | 'pending') => void
  disabled: boolean
  busy: boolean
  on_connect: () => void
  on_disconnect: () => void
}): JSX.Element {
  const {
    settings,
    tenant_id,
    client_id,
    years,
    certificate_selection_open,
    on_tenant_id,
    on_client_id,
    on_years,
    on_open_certificate_selection,
    on_cancel_certificate_selection,
    on_generate,
    on_activate,
    on_delete,
    disabled,
    busy,
    on_connect,
    on_disconnect,
  } = props
  const certificate_actions_disabled = disabled || busy
  const certificates: { certificate: Microsoft365Certificate; slot: 'active' | 'pending'; activate: boolean }[] = []
  if (settings.certificate !== null) certificates.push({ certificate: settings.certificate, slot: 'active', activate: false })
  if (settings.pending_certificate !== null) certificates.push({ certificate: settings.pending_certificate, slot: 'pending', activate: true })

  return (
    <>
      <div className="form-field">
        <label htmlFor="settings-microsoft365-tenant-id" className="form-field-label">Tenant-ID</label>
        <div className="form-field-control">
          <input
            id="settings-microsoft365-tenant-id"
            className="input"
            type="text"
            value={tenant_id}
            placeholder="z. B. firma.onmicrosoft.com"
            disabled={disabled}
            onChange={event => on_tenant_id(event.target.value)}
          />
        </div>
      </div>
      <div className="form-field">
        <label htmlFor="settings-microsoft365-client-id" className="form-field-label">Client-ID</label>
        <div className="form-field-control">
          <input
            id="settings-microsoft365-client-id"
            className="input"
            type="text"
            value={client_id}
            placeholder="00000000-0000-0000-0000-000000000000"
            disabled={disabled}
            onChange={event => on_client_id(event.target.value)}
          />
        </div>
      </div>
      <div className="form-field">
        <span className="form-field-label">Zertifikat</span>
        <div className="form-field-control">
          <div className="settings-certificate">
            {certificates.length === 0 ? <p>Kein Zertifikat</p> : certificates.map(({ certificate, slot, activate }) => (
              <div className="settings-certificate-entry" key={slot}>
                <span>{certificate_text(certificate)}</span>
                <div className="settings-server-actions">
                  <Button
                    label="Herunterladen"
                    icon="download"
                    size="md"
                    href={microsoft365_certificate_url(slot)}
                    download
                    disabled={certificate_actions_disabled}
                  />
                  {activate && <Button
                    label="Aktivieren"
                    size="md"
                    disabled={certificate_actions_disabled}
                    on_click={on_activate}
                  />}
                  <Button
                    label="Löschen"
                    icon="trash"
                    variant="danger"
                    size="md"
                    disabled={certificate_actions_disabled}
                    on_click={() => on_delete(certificate, slot)}
                  />
                </div>
              </div>
            ))}
            <div className="form-field-row">
              <Button
                label="Zertifikat erzeugen"
                icon="plus"
                size="md"
                disabled={certificate_actions_disabled || settings.pending_certificate !== null || certificate_selection_open}
                on_click={on_open_certificate_selection}
              />
            </div>
            {certificate_selection_open && <div className="form-field-row">
              <label htmlFor="settings-microsoft365-certificate-years">Laufzeit</label>
              <select
                id="settings-microsoft365-certificate-years"
                className="input"
                aria-label="Laufzeit"
                value={years}
                disabled={certificate_actions_disabled}
                onChange={event => on_years(Number(event.target.value) as 1 | 2 | 3)}
              >
                {certificate_year_options.map(option => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
              <Button label="OK" size="md" disabled={certificate_actions_disabled} on_click={on_generate} />
              <Button label="Abbrechen" size="md" disabled={certificate_actions_disabled} on_click={on_cancel_certificate_selection} />
            </div>}
          </div>
        </div>
      </div>
      <div className="form-field">
        <span className="form-field-label">Rückleitungsadresse</span>
        <div className="form-field-control">
          <div className="settings-microsoft365-stack">
            <p>{settings.redirect_uri}</p>
            <div className="form-field-row">
              <Button
                label="Kopieren"
                icon="clipboard-copy"
                size="md"
                disabled={!settings.redirect_uri}
                on_click={() => { void copy_to_clipboard(settings.redirect_uri).then(ok => notify(ok ? 'In die Zwischenablage kopiert' : 'Kopieren nicht möglich – bitte die Adresse markieren und kopieren')) }}
              />
            </div>
          </div>
        </div>
      </div>
      <div className="form-field">
        <span className="form-field-label">Verbindung</span>
        <div className="form-field-control">
          <div className="settings-microsoft365-stack">
            <p>{microsoft365_status_text(settings)}</p>
            <div className="form-field-row">
              <Button
                label={microsoft365_connect_label(settings)}
                size="md"
                disabled={disabled || !can_connect_microsoft365(settings)}
                on_click={on_connect}
              />
              {settings.connected && <Button label="Trennen" size="md" disabled={disabled} on_click={on_disconnect} />}
            </div>
          </div>
        </div>
      </div>
    </>
  )
}
