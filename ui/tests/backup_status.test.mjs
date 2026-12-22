import assert from 'node:assert/strict'
import test from 'node:test'
import { readFile } from 'node:fs/promises'
import { format_datetime } from '../src/lib/format.ts'
import {
  auto_text,
  backup_status_line,
  create_backup_poller,
  default_use_password,
  keep_help_text,
  last_backup_text,
  last_restore_text,
  next_backup_text,
  password_mismatch,
  poll_interval_ms,
  restore_confirm_text,
  restore_check_is_current,
  restore_response_actions,
  restore_response_is_current,
  restore_disabled,
  restore_password_fields_visible,
  restore_text,
  run_disabled_reason,
  running_text,
} from '../src/lib/backup_status.ts'

const empty_status = {
  settings: { path: '', every: null, unit: null, start: null, keep: 14 },
  password_set: false,
  auto: { active: false, reason: 'kein Backup-Ordner eingetragen' },
  next_run_at: null,
  running: null,
  last_result: null,
  restore: null,
  last_restore: null,
}

test('auto_text reports active and inactive backup schedules', () => {
  assert.equal(auto_text({ ...empty_status, auto: { active: true, reason: null } }), 'Auto-Backup an')
  assert.equal(auto_text(empty_status), 'Auto-Backup aus')
})

test('backup_status_line uses the required labels and separators', () => {
  assert.equal(backup_status_line(empty_status), 'Auto-Backup aus – Letztes Backup: noch keins – Nächstes Backup: –')
  const status = { ...empty_status, auto: { active: true, reason: null } }
  assert.match(backup_status_line(status), /^Auto-Backup an – Letztes Backup:/)
  assert.equal(backup_status_line(status), 'Auto-Backup an – Letztes Backup: noch keins – Nächstes Backup: –')
})

test('last_backup_text reports no result or formats the finish time', () => {
  assert.equal(last_backup_text(empty_status), 'Letztes Backup: noch keins')
  const status = { ...empty_status, last_result: { trigger: 'manual', ok: true, message: 'Backup erstellt: file.mbak (1 MB)', file: 'file.mbak', size: 1048576, started_at: '2026-12-03T10:00:00Z', finished_at: '2026-12-03T10:12:34Z' } }
  assert.equal(last_backup_text(status), `Letztes Backup: ${format_datetime('2026-12-03T10:12:34Z')} – Backup erstellt: file.mbak (1 MB)`)
})

test('next_backup_text formats the next run or shows a dash', () => {
  assert.equal(next_backup_text(empty_status), 'Nächstes Backup: –')
  assert.equal(next_backup_text({ ...empty_status, next_run_at: '2026-12-03T10:12:34Z' }), `Nächstes Backup: ${format_datetime('2026-12-03T10:12:34Z')}`)
})

test('running_text includes the start time only while a backup runs', () => {
  assert.equal(running_text(empty_status), null)
  assert.equal(running_text({ ...empty_status, running: { trigger: 'auto', started_at: '2026-12-03T10:00:00Z' } }), `Backup läuft seit ${format_datetime('2026-12-03T10:00:00Z')}`)
})

test('poll_interval_ms is short during backup or restore and long otherwise', () => {
  assert.equal(poll_interval_ms(empty_status), 30000)
  assert.equal(poll_interval_ms({ ...empty_status, running: { trigger: 'manual', started_at: '2026-12-03T10:00:00Z' } }), 2000)
  assert.equal(poll_interval_ms({ ...empty_status, restore: { state: 'preparing', requested_at: '2026-12-03T10:00:00Z' } }), 2000)
})

test('run_disabled_reason requires only a backup folder', () => {
  assert.equal(run_disabled_reason(empty_status), 'Kein Backup-Ordner eingetragen')
  assert.equal(run_disabled_reason({ ...empty_status, settings: { ...empty_status.settings, path: '  ' } }), 'Kein Backup-Ordner eingetragen')
  assert.equal(run_disabled_reason({ ...empty_status, settings: { ...empty_status.settings, path: '/backups' } }), null)
})

test('restore checks ignore responses after the selected file changes or is cancelled', () => {
  const controller = new AbortController()
  assert.equal(restore_check_is_current(4, 5, controller.signal), false)
  assert.equal(restore_check_is_current(5, 5, controller.signal), true)
  controller.abort()
  assert.equal(restore_check_is_current(5, 5, controller.signal), false)
})

test('restore ignores a delayed check result after the panel closes', async () => {
  const controller = new AbortController()
  let resolve_request
  let check_state = 'checking'
  const request = new Promise(resolve => { resolve_request = resolve }).then(result => {
    if (restore_check_is_current(7, 7, controller.signal)) check_state = result
  })

  controller.abort()
  resolve_request('ready')
  await request
  assert.equal(check_state, 'checking')
})

test('restore response still applies backup status after the panel closes', async () => {
  let panel_open = true
  let resolve_response
  const applied = []
  const panel_updates = []
  const pending_response = new Promise(resolve => { resolve_response = resolve })
  const apply_response = pending_response.then(status => {
    const actions = restore_response_actions(panel_open)
    applied.push(status)
    if (actions.update_panel) panel_updates.push(status)
  })

  panel_open = false
  const response_status = { ...empty_status, restore: { state: 'preparing', requested_at: '2026-12-03T10:00:00Z' } }
  resolve_response(response_status)
  await apply_response
  assert.deepEqual(applied, [response_status])
  assert.deepEqual(panel_updates, [])
  assert.deepEqual(restore_response_actions(false), { update_panel: false })

  const source = await readFile(new URL('../src/features/settings/RestorePanel.tsx', import.meta.url), 'utf8')
  const start_restore = source.match(/const start_restore = async \(\) => \{([\s\S]*?)\n  }/)
  assert.ok(start_restore)
  assert.match(start_restore[1], /on_status\(next_status, request_sequence\)/)
  assert.doesNotMatch(start_restore[1], /if \(actions\.apply_status\)/)
  const finish = start_restore[1].match(/} finally \{([\s\S]*?)\n    }/)
  assert.ok(finish)
  assert.match(finish[1], /if \(open_ref\.current\)/)
  assert.match(finish[1], /request_session === panel_session\.current/)
})

test('a late restore response cannot replace a newer poll result', async () => {
  let sequence = 0
  const request_sequence = ++sequence
  let status = 'restore accepted'
  sequence += 1
  status = 'newer poll result'
  if (restore_response_is_current(request_sequence, sequence)) status = 'late restore response'
  assert.equal(status, 'newer poll result')
  assert.equal(restore_response_is_current(sequence, sequence), true)

  const source = await readFile(new URL('../src/features/settings/use_backup.ts', import.meta.url), 'utf8')
  assert.match(source, /if \(!restore_response_is_current\(request_sequence, restore_sequence\.current\)\) return/)
})

test('backup toolbar action exposes and clears its disabled-reason tooltip', async () => {
  const toolbar = await readFile(new URL('../src/components/Toolbar.tsx', import.meta.url), 'utf8')
  const settings = await readFile(new URL('../src/pages/SettingsPage.tsx', import.meta.url), 'utf8')
  const button = await readFile(new URL('../src/components/Button.tsx', import.meta.url), 'utf8')
  assert.match(toolbar, /title\?: string/)
  assert.match(toolbar, /<BaseButton\b[^>]*\btitle=\{title\}/)
  assert.match(button, /<button\b[^>]*\btitle=\{title\}/)
  assert.match(settings, /label: 'Backup erstellen',[\s\S]*?title: backup\.disabled_reason \?\? undefined/)
})

test('settings toolbar shows the actions in order with their assigned icons', async () => {
  const settings = await readFile(new URL('../src/pages/SettingsPage.tsx', import.meta.url), 'utf8')
  const actions = settings.match(/const actions: ToolbarAction\[\] = ([\s\S]*?)\n\s*useEffect\(/)
  assert.ok(actions)
  assert.match(settings, /<PageHeader title="Einstellungen" actions=\{actions\} \/>/)
  const buttons = [...actions[1].matchAll(/\{ label: '([^']+)', icon: '([^']+)'(, primary: true)?/g)]
  assert.deepEqual(buttons.map(([, label, icon, primary]) => [label, icon, Boolean(primary)]), [
    ['Speichern', 'save', true],
    ['Backup erstellen', 'archive', false],
    ['Backup einspielen', 'archive-restore', false],
    ['Update einspielen', 'upload', false],
    ['Server neu starten', 'server', false],
  ])
  assert.doesNotMatch(settings, /Jetzt sichern/)
})

test('sidebar shows only Abmelden for every account in either sidebar state', async () => {
  const sidebar = await readFile(new URL('../src/components/Sidebar.tsx', import.meta.url), 'utf8')
  const account = sidebar.match(/<div className="sidebar-account">([\s\S]*?)<\/div>/)
  assert.ok(account)
  const button = account[1].trim().match(/^<button\b([^<]*?) aria-label="Abmelden">\s*<Icon name="log-out" size="md" \/>\s*\{!collapsed && <span>Abmelden<\/span>\}\s*<\/button>$/)
  assert.ok(button, 'expanded sidebar has only the Abmelden button, with no account name or email')
  assert.match(button[1], /title=\{collapsed \? 'Abmelden' : undefined\}/)
})

test('restore panel clears its password when closed', async () => {
  const source = await readFile(new URL('../src/features/settings/RestorePanel.tsx', import.meta.url), 'utf8')
  const close_panel = source.match(/const close_panel = \(\) => \{([\s\S]*?)\n  \}/)
  assert.ok(close_panel)
  assert.match(close_panel[1], /set_restore_password\(''\)/)
})

test('restore controls follow the backup check state', () => {
  for (const state of ['idle', 'checking', 'failed']) {
    const check = state === 'failed' ? { state, error: 'Prüfung fehlgeschlagen' } : { state }
    assert.equal(restore_disabled(check), true)
    assert.equal(restore_password_fields_visible(check), true)
  }
  assert.equal(restore_disabled({ state: 'ready', encrypted: true }), false)
  assert.equal(restore_password_fields_visible({ state: 'ready', encrypted: true }), true)
  assert.equal(restore_disabled({ state: 'ready', encrypted: false }), false)
  assert.equal(restore_password_fields_visible({ state: 'ready', encrypted: false }), false)
})

test('password_mismatch only reports unequal passwords', () => {
  assert.equal(password_mismatch('secret', 'secret'), null)
  assert.equal(password_mismatch('secret', 'other'), 'Passwörter stimmen nicht überein')
})

test('restore_text describes both restore phases', () => {
  assert.equal(restore_text(empty_status), null)
  assert.equal(restore_text({ ...empty_status, restore: { state: 'preparing', requested_at: '2026-12-03T10:00:00Z' } }), 'Backup wird vorbereitet …')
  assert.equal(restore_text({ ...empty_status, restore: { state: 'restarting', requested_at: '2026-12-03T10:00:00Z' } }), 'Backup wird eingespielt – Marathon startet neu')
})

test('last_restore_text formats the last restore finish time', () => {
  assert.equal(last_restore_text(empty_status), null)
  assert.equal(last_restore_text({ ...empty_status, last_restore: { ok: true, message: 'Einstellungen und Daten', finished_at: '2026-12-03T10:12:34Z' } }), `Letztes Einspielen: Einstellungen und Daten (${format_datetime('2026-12-03T10:12:34Z')})`)
})

test('default password choice and fixed help texts follow the specification', () => {
  assert.equal(default_use_password(false), true)
  assert.equal(default_use_password(true), false)
  assert.equal(restore_confirm_text, 'Backup einspielen? Die gewählten Teile werden ersetzt, Marathon startet danach neu. Laufende Jobs des Server-Workers werden abgebrochen.')
  assert.equal(keep_help_text, 'Automatische Backups; ältere werden gelöscht, manuelle bleiben')
})


function fake_timers() {
  let next_id = 0
  const timers = new Map()
  return {
    set_timeout(callback, delay_ms) {
      const timer_id = next_id++
      timers.set(timer_id, { callback, delay_ms })
      return timer_id
    },
    clear_timeout(timer_id) {
      timers.delete(timer_id)
    },
    delays() {
      return [...timers.values()].map(({ delay_ms }) => delay_ms)
    },
    run_next() {
      const [timer_id, timer] = timers.entries().next().value
      timers.delete(timer_id)
      timer.callback()
    },
  }
}

const running_status = {
  ...empty_status,
  running: { trigger: 'manual', started_at: '2026-12-03T10:00:00Z' },
}

test('backup poller retries failed reads and chooses the interval from the next status', async () => {
  const timers = fake_timers()
  const errors = []
  const statuses = []
  let requests = 0
  const poller = create_backup_poller({
    get_status: async () => {
      requests += 1
      if (requests === 1) throw new Error('temporary failure')
      return running_status
    },
    on_status: status => statuses.push(status),
    on_error: error => errors.push(error.message),
    set_timeout: timers.set_timeout,
    clear_timeout: timers.clear_timeout,
  })

  poller.start()
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(errors, ['temporary failure'])
  assert.deepEqual(timers.delays(), [30000])
  timers.run_next()
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(statuses, [running_status])
  assert.deepEqual(timers.delays(), [2000])
  poller.stop()
  assert.deepEqual(timers.delays(), [])
})

test('backup poller ignores a delayed response made stale by an action', async () => {
  const timers = fake_timers()
  const statuses = []
  let resolve_first
  let first_signal
  let requests = 0
  const poller = create_backup_poller({
    get_status: async (_ignored, signal) => {
      requests += 1
      if (requests === 1) {
        first_signal = signal
        return new Promise(resolve => { resolve_first = resolve })
      }
      return running_status
    },
    on_status: status => statuses.push(status),
    on_error: error => { throw error },
    set_timeout: timers.set_timeout,
    clear_timeout: timers.clear_timeout,
  })

  poller.start()
  poller.schedule(running_status)
  assert.equal(first_signal.aborted, true)
  resolve_first(empty_status)
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(statuses, [])
  assert.deepEqual(timers.delays(), [2000])
  timers.run_next()
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(statuses, [running_status])
  poller.stop()
})

test('stopping backup polling aborts a never-ending request and ignores its late result', async () => {
  const timers = fake_timers()
  const statuses = []
  let resolve_request
  let request_signal
  const poller = create_backup_poller({
    get_status: async (_ignored, signal) => {
      request_signal = signal
      return new Promise(resolve => { resolve_request = resolve })
    },
    on_status: status => statuses.push(status),
    on_error: error => { throw error },
    set_timeout: timers.set_timeout,
    clear_timeout: timers.clear_timeout,
  })

  poller.start()
  poller.stop()
  assert.equal(request_signal.aborted, true)
  assert.deepEqual(timers.delays(), [])
  resolve_request(empty_status)
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(statuses, [])
  assert.deepEqual(timers.delays(), [])
})
