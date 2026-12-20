import assert from 'node:assert/strict'
import test from 'node:test'
import { open_output_after_change, output_profile_text, toggle_output } from '../src/lib/output_list.ts'

const reference = { id: 'p', revision: 1 }

test('toggle_output opens, switches and closes the single open output', () => {
  assert.equal(toggle_output(null, 'a'), 'a')
  assert.equal(toggle_output('a', 'b'), 'b')
  assert.equal(toggle_output('b', 'b'), null)
})

test('open_output_after_change tracks the row by id after a move or removal', () => {
  assert.equal(open_output_after_change('a', [{ id: 'b' }, { id: 'a' }]), 'a')
  assert.equal(open_output_after_change('a', [{ id: 'b' }, null, 'a', {}, { id: 1 }]), null)
  assert.equal(open_output_after_change(null, [{ id: 'a' }]), null)
})

test('output_profile_text resolves names and distinguishes missing and unknown profiles', () => {
  const refs = { p: { name: 'Referenzname' } }
  const profiles = [{ id: 'other', name: 'Anderes Profil' }, { id: 'p', revision: 2, name: 'Profilname' }]
  assert.deepEqual(output_profile_text(null, profiles, refs), { text: 'Kein Profil', dim: true })
  assert.deepEqual(output_profile_text(reference, profiles, refs), { text: 'Profilname', dim: false })
  assert.deepEqual(output_profile_text(reference, undefined, refs), { text: 'Referenzname', dim: false })
  assert.deepEqual(output_profile_text(reference, [profiles[0]], {}), { text: 'Profil unbekannt', dim: true })
})
