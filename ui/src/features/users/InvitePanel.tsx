import { useEffect, useState } from 'react'
import { ApiError, invite_users } from '../../data/api'
import type { InvitationResult } from '../../data/types'
import { invitation_message } from '../../lib/invitations'
import { notify } from '../../components/Toast'
import { SlidePanel } from '../../components/SlidePanel'
import '../../components/FormField.css'

const email_title = 'Mehrere Adressen mit ; trennen'

export function InvitePanel({ open, on_close, on_invited }: { open: boolean; on_close: () => void; on_invited: (result: InvitationResult) => void }) {
  const [emails, set_emails] = useState('')
  const [error, set_error] = useState('')
  const [sending, set_sending] = useState(false)

  useEffect(() => {
    if (!open) return
    set_emails('')
    set_error('')
  }, [open])

  async function send_invitations() {
    set_sending(true)
    set_error('')
    try {
      const result = await invite_users(emails)
      notify(invitation_message(result))
      on_invited(result)
      set_emails('')
      on_close()
    } catch (caught: unknown) {
      set_error(caught instanceof ApiError ? caught.detail : caught instanceof Error ? caught.message : String(caught))
    } finally {
      set_sending(false)
    }
  }

  const handle_close = () => {
    if (!sending) on_close()
  }

  return (
    <SlidePanel
      open={open}
      icon="plus"
      title="Einladen"
      on_close={handle_close}
      actions={[
        { label: 'Abbrechen', icon: 'close', on_click: handle_close, disabled: sending },
        { label: 'Einladung senden', icon: 'send', on_click: () => void send_invitations(), primary: true, disabled: sending || emails.trim() === '' },
      ]}
    >
      <div className="form-field">
        <label htmlFor="invite-emails" className="form-field-label" title={email_title}>E-Mail-Adressen</label>
        <div className="form-field-control">
          <textarea
            id="invite-emails"
            className="input"
            title={email_title}
            rows={5}
            value={emails}
            disabled={sending}
            onChange={event => set_emails(event.target.value)}
          />
        </div>
      </div>
      {error && <div className="invite-panel-error form-field-error" role="alert">{error}</div>}
    </SlidePanel>
  )
}
