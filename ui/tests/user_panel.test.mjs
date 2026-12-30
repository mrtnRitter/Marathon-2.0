import assert from 'node:assert/strict'
import test from 'node:test'
import { can_save_user, panel_title, test_dummy_id, toggle_all, toggle_id, user_changes, user_locked } from '../src/lib/user_panel.ts'

const user = (overrides = {}) => ({ id: 'user-1', protected: false, display_name: 'Alex Beispiel', email: 'alex@example.com', ...overrides })

test('locks protected and test-dummy accounts only', () => {
  assert.equal(user_locked(user({ protected: true })), true)
  assert.equal(user_locked(user({ id: test_dummy_id })), true)
  assert.equal(user_locked(user()), false)
})

test('chooses the account title and email fallback', () => {
  assert.equal(panel_title({ protected: true, display_name: 'Alex Beispiel', email: 'alex@example.com' }), 'Server')
  assert.equal(panel_title({ protected: false, display_name: 'Alex Beispiel', email: 'alex@example.com' }), 'Alex Beispiel')
  assert.equal(panel_title({ protected: false, display_name: '', email: 'alex@example.com' }), 'alex@example.com')
})

test('returns only changed normalized name and trimmed email fields', () => {
  const current = user()
  assert.deepEqual(user_changes(current, ' Alex   Beispiel ', 'alex@example.com'), {})
  assert.deepEqual(user_changes(current, 'Alex Beispiel', 'ALEX@EXAMPLE.COM'), {})
  assert.deepEqual(user_changes(current, '  Alex   Muster ', ' alex@example.com '), { name: 'Alex Muster' })
  assert.deepEqual(user_changes(current, 'Alex Beispiel', ' new@example.com '), { email: 'new@example.com' })
})

test('allows saving only unlocked, idle, valid changed accounts', () => {
  assert.equal(can_save_user(user({ protected: true }), 'Alex Beispiel', 'alex@example.com', false), false)
  assert.equal(can_save_user(user(), 'Alex Muster', 'alex@example.com', true), false)
  assert.equal(can_save_user(user(), 'Alex', 'alex@example.com', false), false)
  assert.equal(can_save_user(user(), 'Alex Beispiel', '  ', false), false)
  assert.equal(can_save_user(user(), 'Alex Beispiel', 'ALEX@EXAMPLE.COM', false), false)
  assert.equal(can_save_user(user(), 'Alex Muster', 'alex@example.com', false), true)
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
