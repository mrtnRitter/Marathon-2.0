import { useState } from 'react'
import { Button } from './Button'
import { ConfirmDialog } from './ConfirmDialog'
import { use_auth_user } from '../data/auth'
import { break_edit_lock } from '../data/api'
import type { ObjectType } from '../data/types'
import { lock_holder_name, type EditLockState } from '../lib/edit_lock'
import './EditLockNotice.css'

export function EditLockNotice(props: { object_type: ObjectType; object_id: string; state: EditLockState; on_retry: () => void }) {
  const { object_type, object_id, state, on_retry } = props
  const [breaking, set_breaking] = useState(false)
  const [confirmation_name, set_confirmation_name] = useState<string | null>(null)
  const is_admin = use_auth_user()?.role === 'admin'

  if (state.status === 'idle' || state.status === 'acquiring' || state.status === 'held') return null

  const holder_name = lock_holder_name(state.message)
  const message = state.message ?? ''

  async function clear_lock(): Promise<void> {
    if (breaking || confirmation_name === null) return
    set_breaking(true)
    set_confirmation_name(null)
    try {
      await break_edit_lock(object_type, object_id)
      on_retry()
    } catch {
      // The API client already displays errors.
    } finally {
      set_breaking(false)
    }
  }

  return (
    <div className="edit-lock-notice" role="alert">
      <span>{message}</span>
      {is_admin && state.conflict && (
        <Button label="Sperre aufheben" disabled={breaking} on_click={() => set_confirmation_name(holder_name ?? 'einem anderen Nutzer')} />
      )}
      <ConfirmDialog
        open={confirmation_name !== null}
        title="Bearbeitungssperre aufheben?"
        text={`Bearbeitungssperre von ${confirmation_name ?? ''} aufheben? Nicht gespeicherte Änderungen gehen dort verloren.`}
        confirm_label="Sperre aufheben"
        danger
        busy={breaking}
        on_confirm={() => { void clear_lock() }}
        on_cancel={() => set_confirmation_name(null)}
      />
    </div>
  )
}
