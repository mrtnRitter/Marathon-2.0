export type ButtonVariant = 'normal' | 'primary' | 'danger'
export type ButtonSize = 'sm' | 'md' | 'lg'

/** Returns the shared classes for a button or button-shaped link. */
export function button_class_name({ variant = 'normal', size = 'md', icon_only, confirm }: {
  variant?: ButtonVariant
  size?: ButtonSize
  icon_only?: boolean
  confirm?: boolean
}): string {
  const classes = ['button']
  if (size !== 'md') classes.push(`button-${size}`)
  if (variant === 'primary') classes.push('button-primary')
  if (variant === 'danger') classes.push(confirm ? 'danger' : 'button-danger-symbol')
  if (icon_only) classes.push('button-icon-only')
  return classes.join(' ')
}
