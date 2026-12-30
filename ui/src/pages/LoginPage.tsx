import { useRef, useState, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Button } from '../components/Button'
import { ApiError, confirm_admin_code, confirm_auth_code, request_auth_code, set_own_name } from '../data/api'
import { use_auth_actions } from '../data/auth'
import { read_client_hints } from '../lib/client_hints'
import { login_destination, login_mode, prefill_email } from '../lib/login_mode'
import { name_error, needs_name, normalize_name } from '../lib/user_names'
import './LoginPage.css'

function get_error_detail(error: unknown): string {
  return error instanceof ApiError ? error.detail : String(error)
}

export function LoginPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const { set_authenticated_user } = use_auth_actions()
  const mode = login_mode(location.search)
  const [email, set_email] = useState(() => prefill_email(location.search))
  const [code, set_code] = useState('')
  const [sent_detail, set_sent_detail] = useState('')
  const [error, set_error] = useState('')
  const [submitting, set_submitting] = useState(false)
  const form_ref = useRef<HTMLFormElement>(null)
  const send_disabled = submitting || !email.trim()
  const sign_in_disabled = submitting || !/^\d{6}$/.test(code)
  const submit_form = () => form_ref.current?.requestSubmit()

  const send_code = async (event?: FormEvent) => {
    event?.preventDefault()
    if (event && send_disabled) return
    set_error('')
    set_submitting(true)
    try {
      const response = await request_auth_code(email)
      set_sent_detail(response.detail)
      set_code('')
    } catch (reason) {
      set_error(get_error_detail(reason))
    } finally {
      set_submitting(false)
    }
  }

  const sign_in = async (event: FormEvent) => {
    event.preventDefault()
    if (sign_in_disabled) return
    set_error('')
    set_submitting(true)
    try {
      const hints = await read_client_hints()
      const user = mode === 'email'
        ? await confirm_auth_code(email, code, hints ?? undefined)
        : await confirm_admin_code(code, hints ?? undefined)
      set_authenticated_user(user)
      if (!needs_name(user)) navigate(login_destination(location.search, window.location.origin), { replace: true })
    } catch (reason) {
      set_error(get_error_detail(reason))
    } finally {
      set_submitting(false)
    }
  }

  const render_code_field = (label: string) => (
    <>
      <label htmlFor="login-code">{label}</label>
      <input
        id="login-code"
        className="input login-code-input"
        type="text"
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={6}
        placeholder="123456"
        value={code}
        disabled={submitting}
        onChange={event => set_code(event.target.value.replace(/\D/g, '').slice(0, 6))}
      />
    </>
  )

  return (
    <main className="login-page">
      <section className="login-card panel">
        <h1>Bei Marathon anmelden</h1>
        {mode === 'email' ? (
          !sent_detail ? (
            <>
              <form ref={form_ref} className="login-form" onSubmit={event => { void send_code(event) }}>
                <label htmlFor="login-email">E-Mail-Adresse</label>
                <input
                  id="login-email"
                  className="input"
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  disabled={submitting}
                  onChange={event => set_email(event.target.value)}
                />
                <Button label="Code senden" variant="primary" size="lg" disabled={send_disabled} on_click={submit_form} />
              </form>
              {error && <p className="login-error" role="alert">{error}</p>}
            </>
          ) : (
            <>
              <p className="login-detail">{sent_detail}</p>
              <form ref={form_ref} className="login-form" onSubmit={event => { void sign_in(event) }}>
                {render_code_field('Code')}
              </form>
              {error && <p className="login-error" role="alert">{error}</p>}
              <div className="login-actions">
                <Button label="Andere Adresse" variant="normal" size="lg" disabled={submitting} on_click={() => { set_sent_detail(''); set_code(''); set_error('') }} />
                <div className="login-actions-end">
                  <Button label="Neuen Code senden" variant="normal" size="lg" disabled={submitting} on_click={() => { void send_code() }} />
                  <Button label="Anmelden" variant="primary" size="lg" disabled={sign_in_disabled} on_click={submit_form} />
                </div>
              </div>
            </>
          )
        ) : (
          <>
            <form ref={form_ref} className="login-form" onSubmit={event => { void sign_in(event) }}>
              {render_code_field(mode === 'admin' ? 'Admin-Code' : 'Test-Dummy-Code')}
              <Button label="Anmelden" variant="primary" size="lg" disabled={sign_in_disabled} on_click={submit_form} />
            </form>
            {error && <p className="login-error" role="alert">{error}</p>}
          </>
        )}
      </section>
    </main>
  )
}

export function NamePrompt() {
  const location = useLocation()
  const navigate = useNavigate()
  const { set_authenticated_user } = use_auth_actions()
  const [value, set_value] = useState('')
  const [api_error, set_api_error] = useState('')
  const [submitting, set_submitting] = useState(false)
  const validation_error = value ? name_error(value) : ''

  const save_name = async (event?: FormEvent) => {
    event?.preventDefault()
    if (submitting || name_error(value)) return
    set_api_error('')
    set_submitting(true)
    try {
      const updated = await set_own_name(normalize_name(value))
      navigate(login_destination(location.search, window.location.origin), { replace: true })
      set_authenticated_user(updated)
    } catch (reason) {
      set_api_error(get_error_detail(reason))
    } finally {
      set_submitting(false)
    }
  }

  return (
    <main className="login-page">
      <section className="login-card panel">
        <h1>Wie heißt Du?</h1>
        <form className="login-form" onSubmit={event => { void save_name(event) }}>
          <label htmlFor="login-name">Name</label>
          <input
            id="login-name"
            className="input"
            type="text"
            autoComplete="name"
            placeholder="Vorname Nachname"
            value={value}
            disabled={submitting}
            onChange={event => { set_value(event.target.value); set_api_error('') }}
          />
          {(validation_error || api_error) && <p className="login-error" role="alert">{validation_error || api_error}</p>}
          <Button label="Weiter" variant="primary" size="lg" disabled={submitting || Boolean(name_error(value))} on_click={() => { void save_name() }} />
        </form>
      </section>
    </main>
  )
}
