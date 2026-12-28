import type { JSX } from 'react'
import { Button } from '../../components/Button'
import type { Microsoft365Settings } from '../../data/types'
import { can_connect_microsoft365, microsoft365_connect_label, microsoft365_status_text } from '../../lib/microsoft365'

export function Microsoft365Fields(props: {
  settings: Microsoft365Settings
  tenant_id: string
  client_id: string
  client_secret: string
  on_tenant_id: (value: string) => void
  on_client_id: (value: string) => void
  on_client_secret: (value: string) => void
  disabled: boolean
  on_connect: () => void
  on_disconnect: () => void
}): JSX.Element {
  const { settings, tenant_id, client_id, client_secret, on_tenant_id, on_client_id, on_client_secret, disabled, on_connect, on_disconnect } = props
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
        <label htmlFor="settings-microsoft365-client-secret" className="form-field-label">Client-Secret</label>
        <div className="form-field-control">
          <input
            id="settings-microsoft365-client-secret"
            className="input"
            type="password"
            autoComplete="new-password"
            value={client_secret}
            placeholder={settings.secret_set ? 'Gespeichert – leer lassen, um es beizubehalten' : 'Nicht gesetzt'}
            disabled={disabled}
            onChange={event => on_client_secret(event.target.value)}
          />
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
