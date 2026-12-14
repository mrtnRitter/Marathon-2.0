import { useRef, useState } from 'react'
import { SlidePanel } from '../../components/SlidePanel'
import type { UpdateStatus } from '../../data/types'
import { format_time } from '../../lib/format'
import { last_update_text, pending_update_text } from '../../lib/update_status'

interface Props {
  open: boolean
  status: UpdateStatus | null
  loading: boolean
  uploading: boolean
  on_upload: (file: File) => void
  on_cancel_upload: () => void
  on_cancel_update: () => void
  on_close: () => void
}

export function UpdatePanel({ open, status, loading, uploading, on_upload, on_cancel_upload, on_cancel_update, on_close }: Props) {
  const file_input = useRef<HTMLInputElement>(null)
  const [selected_file, set_selected_file] = useState<File | null>(null)
  const pending_text = pending_update_text(status?.pending ?? null)
  const last_text = last_update_text(status?.last_result ?? null, format_time)

  const close = () => {
    if (uploading) on_cancel_upload()
    set_selected_file(null)
    on_close()
  }

  const choose_file = (file: File | undefined) => {
    set_selected_file(file ?? null)
  }

  return (
    <SlidePanel open={open} title="Update einspielen" icon="upload" on_close={close} actions={[
      { label: 'Abbrechen', icon: 'close', on_click: close },
      { label: 'Update einspielen', icon: 'upload', primary: true,
        on_click: () => { if (selected_file) on_upload(selected_file) },
        disabled: !selected_file || loading || uploading || Boolean(status?.pending) },
    ]}>
      {status && <p>Installierte Version {status.installed_version}</p>}
      <p>Update einspielen? Marathon startet danach neu. Laufende Jobs des Server-Workers laufen vorher zu Ende; Worker-Clients arbeiten weiter.</p>
      <div className="form-field">
        <div className="form-field-control">
          <input ref={file_input} type="file" accept=".mpkg" hidden
            onChange={event => {
              choose_file(event.currentTarget.files?.[0])
              event.currentTarget.value = ''
            }} />
          <button type="button" className="button" disabled={loading || uploading || Boolean(status?.pending)}
            onClick={() => file_input.current?.click()}>Paket wählen …</button>
          {selected_file && <span>{selected_file.name}</span>}
        </div>
      </div>
      {pending_text && <div className="form-field">
        <p>{pending_text}</p>
        {status?.pending?.state === 'waiting' && <button type="button" className="button" onClick={on_cancel_update}>Update abbrechen</button>}
      </div>}
      {last_text && <p>{last_text}</p>}
    </SlidePanel>
  )
}
