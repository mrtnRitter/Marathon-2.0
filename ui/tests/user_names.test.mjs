import assert from 'node:assert/strict'
import test from 'node:test'
import { compare_users, name_error, name_error_text, name_parts, needs_name, normalize_name } from '../src/lib/user_names.ts'

test('validates and normalizes names', () => {
  for (const name of ['Volker Schulze', '  volker   schulze ', 'Hans-Peter Müller', "O'Neill Smith"]) {
    assert.equal(name_error(name), '')
  }
  assert.equal(normalize_name('  volker   schulze '), 'volker schulze')
  assert.equal(name_error('Volker'), name_error_text)
  assert.equal(name_error('Volker von Schulze'), name_error_text)
  assert.equal(name_error('Volker Schulze2'), name_error_text)
  assert.equal(name_error('Volker -Schulze'), name_error_text)
  assert.equal(name_error('Volker Schulze-'), name_error_text)
  assert.equal(name_error(`A${'a'.repeat(98)} B`), name_error_text)
})

test('splits normalized names into first and remaining last name', () => {
  assert.deepEqual(name_parts('  Hans-Peter   Müller '), { first: 'Hans-Peter', last: 'Müller' })
  assert.deepEqual(name_parts('Single'), { first: 'Single', last: '' })
})

test('detects accounts that still need a name', () => {
  assert.equal(needs_name(null), false)
  assert.equal(needs_name(undefined), false)
  assert.equal(needs_name({ display_name: '' }), true)
  assert.equal(needs_name({ display_name: '  ' }), true)
  assert.equal(needs_name({ display_name: 'A B' }), false)
})

test('sorts empty names last and names and emails case-insensitively', () => {
  const user = (display_name, email) => ({ display_name, email })
  assert.ok(compare_users(user('anna b', 'z@example.com'), user('Bernd A', 'a@example.com')) < 0)
  assert.ok(compare_users(user('Anna B', 'a@example.com'), user('anna b', 'z@example.com')) < 0)
  assert.ok(compare_users(user('', 'a@example.com'), user('Zed User', 'z@example.com')) > 0)
})

test('counts supplementary Unicode letters like the server', () => {
  const letter = String.fromCodePoint(0x10400)
  assert.equal(name_error(letter.repeat(50) + ' A'), '')
})

test('uses the server whitespace set for name normalization', () => {
  assert.deepEqual(
    [name_error('Ada\u001cLovelace'), name_error('Ada\uFEFFLovelace')],
    ['', name_error_text],
  )
})
