export type LoginMode = 'email' | 'admin' | 'test-dummy'

export function login_mode(search: string): LoginMode {
  const params = new URLSearchParams(search)
  if (params.has('admin-code')) return 'admin'
  if (params.has('test-dummy')) return 'test-dummy'
  return 'email'
}

export function prefill_email(search: string): string {
  return new URLSearchParams(search).get('email')?.trim() ?? ''
}

export function login_destination(search: string, origin: string): string {
  const next = new URLSearchParams(search).get('next')
  if (!next?.startsWith('/') || next.startsWith('//')) return '/'
  try {
    return new URL(next, origin).origin === origin ? next : '/'
  } catch {
    return '/'
  }
}
