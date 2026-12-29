import type { JSX } from 'react'
import { Button } from '../../components/Button'
import type { Microsoft365Settings } from '../../data/types'
import {
  can_connect_microsoft365,
  certificate_text,
  certificate_year_options,
  generate_certificate_label,
  microsoft365_connect_label,
  microsoft365_status_text,
  pending_certificate_text,
} from '../../lib/microsoft365'
import { microsoft365_certificate_url } from '../../data/api'

export function Microsoft365Fields(props: {
  settings: Microsoft365Settings
  tenant_id: string
  client_id: string
  years: 1 | 2 | 3
  on_tenant_id: (value: string) => void
  on_client_id: (value: string) => void
  on_years: (value: 1 | 2 | 3) => void
  disabled: boolean
  busy: boolean
  on_generate: () => void
  on_activate: () => void
  on_connect: () => void
  on_disconnect: () => void
}): JSX.Element {
  const {
    settings,
    tenant_id,
    client_id,
    years,
    on_tenant_id,
    on_client_id,
    on_years,
    disabled,
    busy,
    on_generate,
    on_activate,
    on_connect,
    on_disconnect,
  } = props
  const certificate_actions_disabled = disabled || busy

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
          <p>{settings.certificate === null ? 'Kein Zertifikat' : certificate_text(settings.certificate)}</p>
          {settings.certificate !== null && (
            <div className="form-field-row">
              <Button
                label="Herunterladen"
                icon="download"
                size="md"
                href={microsoft365_certificate_url('active')}
                download
                disabled={certificate_actions_disabled}
              />
            </div>
          )}
          {settings.pending_certificate !== null && (
            <>
              <p>{pending_certificate_text(settings.pending_certificate)}</p>
              <div className="form-field-row">
                <Button
                  label="Herunterladen"
                  icon="download"
                  size="md"
                  href={microsoft365_certificate_url('pending')}
                  download
                  disabled={certificate_actions_disabled}
                />
                <Button
                  label="Aktivieren"
                  size="md"
                  disabled={certificate_actions_disabled}
                  on_click={on_activate}
                />
              </div>
            </>
          )}
          <div className="form-field-row">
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
            <Button
              label={generate_certificate_label(settings)}
              icon="plus"
              size="md"
              disabled={certificate_actions_disabled}
              on_click={on_generate}
            />
          </div>
          <p className="form-field-help">Zertifikat herunterladen und in der App-Registrierung unter „Zertifikate &amp; Geheimnisse“ → „Zertifikate“ hochladen. Ein neues Zertifikat erst nach dem Hochladen aktivieren.</p>
        </div>
      </div>
      <div className="form-field">
        <label htmlFor="settings-microsoft365-redirect-uri" className="form-field-label">Rückleitungsadresse</label>
        <div className="form-field-control">
          <input
            id="settings-microsoft365-redirect-uri"
            className="input"
            type="text"
            value={settings.redirect_uri}
            readOnly
          />
          <p className="form-field-help">In der App-Registrierung als Umleitungs-URI für „Web“ eintragen</p>
        </div>
      </div>
      <div className="form-field">
        <span className="form-field-label">Verbindung</span>
        <div className="form-field-control">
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
          <p className="form-field-help">Verwendet die gespeicherten Einstellungen</p>
        </div>
      </div>
    </>
  )
}
