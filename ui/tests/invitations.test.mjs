import assert from 'node:assert/strict'
import test from 'node:test'
import { invitation_message } from '../src/lib/invitations.ts'

test('formats one sent invitation', () => {
  assert.equal(invitation_message({ invited: ['a@example.com'], existing: [] }), 'Einladung gesendet')
})

test('formats multiple sent invitations', () => {
  assert.equal(invitation_message({ invited: ['a@example.com', 'b@example.com'], existing: [] }), '2 Einladungen gesendet')
})

test('adds existing users after sent invitations', () => {
  assert.equal(invitation_message({ invited: ['a@example.com'], existing: ['b@example.com', 'c@example.com'] }), 'Einladung gesendet – schon Nutzer: b@example.com, c@example.com')
})

test('reports existing users when no invitations were sent', () => {
  assert.equal(invitation_message({ invited: [], existing: ['a@example.com', 'b@example.com'] }), 'Schon Nutzer: a@example.com, b@example.com')
})

test('returns an empty message when there are no results', () => {
  assert.equal(invitation_message({ invited: [], existing: [] }), '')
})
