import assert from 'node:assert/strict'
import test from 'node:test'
import { account_label, can_delete_users } from '../src/lib/users.ts'

test('account_label uses Server for protected accounts and email before display name', () => {
  assert.equal(account_label({ protected: true, email: 'server@example.test', display_name: 'Server Account' }), 'Server')
  assert.equal(account_label({ protected: false, email: 'user@example.test', display_name: 'User Name' }), 'user@example.test')
  assert.equal(account_label({ protected: false, email: '', display_name: 'User Name' }), 'User Name')
})

test('can_delete_users requires an unprotected selection without the current user', () => {
  assert.equal(can_delete_users([], 'user-1'), false)
  assert.equal(can_delete_users([{ id: 'user-1', protected: true }], 'other-user'), false)
  assert.equal(can_delete_users([{ id: 'user-1', protected: false }], 'user-1'), false)
  assert.equal(can_delete_users([{ id: 'user-1', protected: false }, { id: 'user-2', protected: false }], 'other-user'), true)
})
