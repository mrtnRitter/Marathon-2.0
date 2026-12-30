import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { can_save_user, email_locked, last_active_text, name_locked, panel_title, test_dummy_id, toggle_all, toggle_id, user_changes } from '../src/lib/user_panel.ts'

const user = (overrides = {}) => ({ id: 'user-1', protected: false, display_name: 'Alex Beispiel', email: 'alex@example.com', ...overrides })

const user_panel_css = readFileSync(new URL('../src/features/users/UserPanel.css', import.meta.url), 'utf8')
const data_table_css = readFileSync(new URL('../src/components/DataTable.css', import.meta.url), 'utf8')
const slide_panel_css = readFileSync(new URL('../src/components/SlidePanel.css', import.meta.url), 'utf8')
const tokens_css = readFileSync(new URL('../src/theme/tokens.css', import.meta.url), 'utf8')

test('Verbindungstabelle bricht langen Gerätetext innerhalb des 520-Pixel-Panels um', () => {
  assert.match(tokens_css, /--width-panel:\s*520px;/)
  assert.match(slide_panel_css, /width:\s*var\(--width-panel\)/)
  assert.match(user_panel_css, /\.user-panel-session-table\s*\{\s*width:\s*100%;\s*table-layout:\s*fixed;/)
  assert.match(data_table_css, /\.data-table td\s*\{[^}]*white-space:\s*nowrap;/)
  assert.match(user_panel_css, /\.data-table td\.user-panel-session-device\s*\{\s*white-space:\s*normal;\s*overflow-wrap:\s*anywhere;/)
})

test('locks only the intended account fields', () => {
  const server = user({ id: 'emergency', protected: true })
  const dummy = user({ id: test_dummy_id })
  assert.equal(name_locked(server), true)
  assert.equal(email_locked(server), false)
  assert.equal(name_locked(dummy), true)
  assert.equal(email_locked(dummy), true)
  assert.equal(name_locked(user()), false)
  assert.equal(email_locked(user()), false)
})

test('chooses the account title and email fallback', () => {
  assert.equal(panel_title({ protected: true, display_name: 'Alex Beispiel', email: 'alex@example.com' }), 'Server')
  assert.equal(panel_title({ protected: false, display_name: 'Alex Beispiel', email: 'alex@example.com' }), 'Alex Beispiel')
  assert.equal(panel_title({ protected: false, display_name: '', email: 'alex@example.com' }), 'alex@example.com')
})

test('returns only changed unlocked normalized fields', () => {
  const current = user()
  assert.deepEqual(user_changes(current, ' Alex   Beispiel ', 'alex@example.com'), {})
  assert.deepEqual(user_changes(current, 'Alex Beispiel', 'ALEX@EXAMPLE.COM'), {})
  assert.deepEqual(user_changes(current, '  Alex   Muster ', ' alex@example.com '), { name: 'Alex Muster' })
  assert.deepEqual(user_changes(current, 'Alex Beispiel', ' new@example.com '), { email: 'new@example.com' })
  const server = user({ id: 'emergency', protected: true })
  assert.deepEqual(user_changes(server, 'New Name', 'new@example.com'), { email: 'new@example.com' })
  assert.deepEqual(user_changes(server, 'New Name', ''), { email: '' })
  assert.deepEqual(user_changes(user({ id: test_dummy_id }), 'New Name', 'new@example.com'), {})
})

test('allows saving only idle changed accounts with valid editable fields', () => {
  const server = user({ id: 'emergency', protected: true })
  assert.equal(can_save_user(server, 'Invalid', 'alex@example.com', false), false)
  assert.equal(can_save_user(server, 'Invalid', 'new@example.com', false), true)
  assert.equal(can_save_user(server, 'Invalid', '', false), true)
  assert.equal(can_save_user(server, 'Invalid', 'new@example.com', true), false)
  assert.equal(can_save_user(user({ id: test_dummy_id }), 'Alex Beispiel', 'new@example.com', false), false)
  assert.equal(can_save_user(user(), 'Alex Muster', 'alex@example.com', true), false)
  assert.equal(can_save_user(user(), 'Alex', 'alex@example.com', false), false)
  assert.equal(can_save_user(user(), 'Alex Beispiel', '  ', false), false)
  assert.equal(can_save_user(user(), 'Alex Beispiel', 'ALEX@EXAMPLE.COM', false), false)
  assert.equal(can_save_user(user(), 'Alex Muster', 'alex@example.com', false), true)
})

test('rounds last activity down at every unit boundary', () => {
  const now = Date.UTC(2026, 11, 30)
  const ago = milliseconds => new Date(now - milliseconds).toISOString()
  const minute = 60_000
  const hour = 60 * minute
  const day = 24 * hour
  const cases = [
    [4 * minute + 59_000, 'gerade aktiv'],
    [5 * minute, 'vor 5 Min aktiv'],
    [59 * minute, 'vor 59 Min aktiv'],
    [60 * minute, 'vor 1 Stunde aktiv'],
    [119 * minute, 'vor 1 Stunde aktiv'],
    [24 * hour, 'vor 1 Tag aktiv'],
    [48 * hour, 'vor 2 Tagen aktiv'],
    [7 * day, 'vor 1 Woche aktiv'],
    [14 * day, 'vor 2 Wochen aktiv'],
    [29 * day, 'vor 4 Wochen aktiv'],
    [30 * day, 'vor 1 Monat aktiv'],
    [60 * day, 'vor 2 Monaten aktiv'],
    [-minute, 'gerade aktiv'],
  ]
  for (const [elapsed, expected] of cases) assert.equal(last_active_text(ago(elapsed), now), expected)
})

test('toggles one selected id without disturbing remaining order', () => {
  assert.deepEqual(toggle_id(['a', 'b'], 'b'), ['a'])
  assert.deepEqual(toggle_id(['a', 'b'], 'c'), ['a', 'b', 'c'])
})

test('toggles all ids as one selection group', () => {
  assert.deepEqual(toggle_all(['a'], ['a', 'b']), ['a', 'b'])
  assert.deepEqual(toggle_all(['b', 'a'], ['a', 'b']), [])
  assert.deepEqual(toggle_all(['other'], ['a', 'b']), ['a', 'b'])
  assert.deepEqual(toggle_all([], []), [])
})
