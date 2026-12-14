import assert from 'node:assert/strict'
import test from 'node:test'
import { trash_item_type_label, trash_purge_confirmation } from '../src/lib/trash.ts'

test('trash_item_type_label maps supported types and preserves unknown values', () => {
  assert.equal(trash_item_type_label('workflow'), 'Workflow')
  assert.equal(trash_item_type_label('preset'), 'Preset')
  assert.equal(trash_item_type_label('profile'), 'Profil')
  assert.equal(trash_item_type_label('custom'), 'custom')
})

test('trash_purge_confirmation mentions workflow assets only when all selected entries are workflows', () => {
  assert.equal(trash_purge_confirmation([{ name: 'A', type: 'workflow' }]), '„A“ wird endgültig gelöscht, mit allen Assets, Jobs und Logs. Das lässt sich nicht rückgängig machen.')
  assert.equal(trash_purge_confirmation([{ name: 'A', type: 'workflow' }, { name: 'B', type: 'workflow' }]), '2 Einträge werden endgültig gelöscht, mit allen Assets, Jobs und Logs. Das lässt sich nicht rückgängig machen.')
  assert.equal(trash_purge_confirmation([{ name: 'Preset', type: 'preset' }]), '„Preset“ wird endgültig gelöscht. Das lässt sich nicht rückgängig machen.')
  assert.equal(trash_purge_confirmation([{ name: 'A', type: 'workflow' }, { name: 'Profile', type: 'profile' }]), '2 Einträge werden endgültig gelöscht. Das lässt sich nicht rückgängig machen.')
})
