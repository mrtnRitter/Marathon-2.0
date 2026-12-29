import { useEffect, useLayoutEffect, useRef, useState, type JSX } from 'react'
import { Link } from 'react-router-dom'
import { use_auth_user } from '../data/auth'
import { use_notices } from '../data/notices'
import { Icon } from './Icon'
import { certificate_banner } from '../lib/certificate_banner'
import './CertificateBanner.css'

const refresh_interval_ms = 60_000

export function CertificateBanner(): JSX.Element | null {
  const notices = use_notices()
  const user = use_auth_user()
  const [now, set_now] = useState(() => new Date())
  const banner = certificate_banner(notices?.mail_certificate_expires_at ?? null, now)
  const has_banner = banner !== null
  const banner_ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const interval = setInterval(() => set_now(new Date()), refresh_interval_ms)
    return () => clearInterval(interval)
  }, [])

  useLayoutEffect(() => {
    const element = banner_ref.current
    const root = document.documentElement
    if (!has_banner || !element) {
      root.style.removeProperty('--banner-height')
      return
    }

    const observer = new ResizeObserver(entries => {
      const entry = entries.find(item => item.target === element)
      if (entry) root.style.setProperty('--banner-height', `${element.getBoundingClientRect().height}px`)
    })
    observer.observe(element)
    root.style.setProperty('--banner-height', `${element.getBoundingClientRect().height}px`)
    return () => {
      observer.disconnect()
      root.style.removeProperty('--banner-height')
    }
  }, [has_banner])

  if (!banner) return null

  const is_admin = user?.role === 'admin'
  const status_class = banner.kind === 'warning' ? 'certificate-banner-warning' : 'certificate-banner-expired'
  return (
    <div ref={banner_ref} className={`certificate-banner ${status_class}`} role={banner.kind === 'warning' ? 'status' : 'alert'}>
      <Icon name="alert" size="md" />
      <span>{banner.text}</span>
      {is_admin && <Link to="/settings">Zu den Einstellungen</Link>}
    </div>
  )
}
