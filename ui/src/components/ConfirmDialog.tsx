import { SlidePanel } from './SlidePanel'

interface Props {
  open: boolean
  title: string
  text: string
  confirm_label: string
  cancel_label?: string
  danger?: boolean
  busy?: boolean
  on_confirm: () => void
  on_cancel: () => void
}

export function ConfirmDialog({ open, title, text, confirm_label, cancel_label = 'Abbrechen', danger = false, busy = false, on_confirm, on_cancel }: Props) {
  return (
    <SlidePanel open={open} title={title} on_close={on_cancel} actions={[
      { label: cancel_label, icon: 'close', on_click: on_cancel, disabled: busy },
      { label: confirm_label, icon: danger ? 'trash' : 'check', on_click: on_confirm, danger, primary: !danger, disabled: busy },
    ]}>
      <p style={{ whiteSpace: 'pre-line' }}>{text}</p>
    </SlidePanel>
  )
}
