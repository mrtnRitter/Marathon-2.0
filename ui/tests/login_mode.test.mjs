import assert from 'node:assert/strict'
import test from 'node:test'
import { login_destination, login_mode, prefill_email } from '../src/lib/login_mode.ts'

test('selects the requested login mode from query parameter presence', () => {
  assert.equal(login_mode('?admin-code'), 'admin')
  assert.equal(login_mode('?test-dummy'), 'test-dummy')
  assert.equal(login_mode('?admin-code&test-dummy'), 'admin')
  assert.equal(login_mode(''), 'email')
  assert.equal(login_mode('?next=/x'), 'email')
})

test('prefills a trimmed email address', () => {
  assert.equal(prefill_email('?email=%20a%40b.de%20'), 'a@b.de')
  assert.equal(prefill_email('?email=a%2Btag%40example.com'), 'a+tag@example.com')
  assert.equal(prefill_email(''), '')
})

test('allows only same-origin single-slash login destinations', () => {
  const origin = 'https://marathon.example'
  assert.equal(login_destination('?next=/x', origin), '/x')
  assert.equal(login_destination('?next=//x', origin), '/')
  assert.equal(login_destination('?next=https%3A%2F%2Fother.example%2Fx', origin), '/')
})
