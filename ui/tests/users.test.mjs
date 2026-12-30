import assert from 'node:assert/strict'
import test from 'node:test'
import { account_label, can_delete_users } from '../src/lib/users.ts'

test('account_label prefers the trimmed display name and falls back to email', () => {
  assert.equal(account_label({ protected: true, email: 'server@example.test', display_name: 'Server Account' }), 'Server')
  assert.equal(account_label({ protected: false, email: 'user@example.test', display_name: ' User Name ' }), 'User Name')
  assert.equal(account_label({ protected: false, email: 'user@example.test', display_name: '  ' }), 'user@example.test')
})

test('can_delete_users requires an unprotected selection without the current user', () => {
  assert.equal(can_delete_users([], 'user-1'), false)
  assert.equal(can_delete_users([{ id: 'user-1', protected: true }], 'other-user'), false)
  assert.equal(can_delete_users([{ id: 'user-1', protected: false }], 'user-1'), false)
  assert.equal(can_delete_users([{ id: 'user-1', protected: false }, { id: 'user-2', protected: false }], 'other-user'), true)
})
