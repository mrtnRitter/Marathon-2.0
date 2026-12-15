import assert from 'node:assert/strict'
import test from 'node:test'
import { days_until_purge, trash_item_type_label, trash_purge_confirmation } from '../src/lib/trash.ts'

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

test('days_until_purge counts local calendar days', () => {
  const now = new Date(2024, 0, 10, 12)
  const purge_at = (days, hour = 12) => new Date(2024, 0, 10 + days, hour).toISOString()
  assert.equal(days_until_purge(purge_at(0), now), 'heute')
  assert.equal(days_until_purge(purge_at(1), now), '1 Tag')
  assert.equal(days_until_purge(purge_at(5), now), '5 Tagen')
  assert.equal(days_until_purge(purge_at(-1), now), 'heute')
  const before_midnight = new Date(2024, 0, 10, 23, 59)
  assert.equal(days_until_purge(purge_at(1, 0), before_midnight), '1 Tag')
})
