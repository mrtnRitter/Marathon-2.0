import assert from 'node:assert/strict'
import test from 'node:test'
import { clean_path_mappings, path_mappings_changed, platform_label, remove_path_mapping, update_path_mapping, uses_path_mappings } from '../src/lib/worker_path_mappings.ts'

test('uses_path_mappings is false only for Windows', () => {
  assert.equal(uses_path_mappings('Windows'), false)
  assert.equal(uses_path_mappings('Linux'), true)
  assert.equal(uses_path_mappings(''), true)
})

test('clean_path_mappings trims fields, removes empty rows, and preserves order', () => {
  assert.deepEqual(clean_path_mappings([
    { share: ' \\\\server\\share  ', local: ' /mnt/share  ' },
    { share: ' ', local: '' },
    { share: '\\\\server\\other', local: '/mnt/other' },
  ]), [
    { share: '\\\\server\\share', local: '/mnt/share' },
    { share: '\\\\server\\other', local: '/mnt/other' },
  ])
})

test('path_mappings_changed compares cleaned rows', () => {
  assert.equal(path_mappings_changed([{ share: ' \\\\server\\share ', local: ' /mnt/share ' }], [{ share: '\\\\server\\share', local: '/mnt/share' }]), false)
  assert.equal(path_mappings_changed([], [{ share: '\\\\server\\share', local: '/mnt/share' }]), true)
})

test('platform_label gives an unknown label only for an empty platform', () => {
  assert.equal(platform_label(''), 'unbekannt')
  assert.equal(platform_label('Linux'), 'Linux')
})

test('update_path_mapping changes one field without mutating the rows', () => {
  const rows = [
    { share: '\\\\server\\share', local: '/mnt/share' },
    { share: '\\\\server\\other', local: '/mnt/other' },
  ]
  const updated = update_path_mapping(rows, 1, 'local', '/media/other')
  assert.deepEqual(updated, [rows[0], { share: rows[1].share, local: '/media/other' }])
  assert.deepEqual(rows, [
    { share: '\\\\server\\share', local: '/mnt/share' },
    { share: '\\\\server\\other', local: '/mnt/other' },
  ])
})

test('remove_path_mapping removes one row without mutating the rows', () => {
  const rows = [
    { share: '\\\\server\\share', local: '/mnt/share' },
    { share: '\\\\server\\other', local: '/mnt/other' },
  ]
  assert.deepEqual(remove_path_mapping(rows, 0), [rows[1]])
  assert.deepEqual(rows, [
    { share: '\\\\server\\share', local: '/mnt/share' },
    { share: '\\\\server\\other', local: '/mnt/other' },
  ])
})
