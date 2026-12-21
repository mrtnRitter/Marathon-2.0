import { button_class_name, type ButtonSize, type ButtonVariant } from '../lib/button'
import { Icon } from './Icon'
import './Button.css'

export interface ButtonProps {
  label: string
  icon?: string
  on_click?: () => void
  disabled?: boolean
  variant?: ButtonVariant
  size?: ButtonSize
  icon_only?: boolean
  confirm?: boolean
  title?: string
  href?: string
  download?: boolean | string
}

/** Renders a native button or a link with the same button styling. */
export function Button({ label, icon, on_click, disabled, variant, size, icon_only, confirm,
  title = icon_only ? label : undefined, href, download }: ButtonProps) {
  const class_name = button_class_name({ variant, size, icon_only, confirm })
  const aria_label = icon_only ? label : undefined
  const content = <>{icon && <Icon name={icon} />}{!icon_only && <span>{label}</span>}</>

  if (href !== undefined) {
    return (
      <a className={class_name} href={disabled ? undefined : href} download={download}
        onClick={disabled ? undefined : on_click} aria-disabled={disabled || undefined} aria-label={aria_label} title={title}>
        {content}
      </a>
    )
  }
  return (
    <button type="button" className={class_name} onClick={on_click} disabled={disabled} aria-label={aria_label} title={title}>
      {content}
    </button>
  )
}
