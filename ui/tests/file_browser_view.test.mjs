import assert from 'node:assert/strict'
import test from 'node:test'
import {
  column_count,
  column_entries,
  date_label,
  next_sort,
  rows_per_column,
  size_label,
  type_label,
} from '../src/lib/file_browser_view.ts'

test('rows_per_column respects the fixed row height and minimum', () => {
  assert.equal(rows_per_column(0), 1)
  assert.equal(rows_per_column(280), 10)
})

test('column_count handles empty and partial final columns', () => {
  assert.equal(column_count(0, 10), 0)
  assert.equal(column_count(25, 10), 3)
})

test('column_entries returns only the requested vertical slice', () => {
  assert.deepEqual(column_entries(Array.from({ length: 25 }, (_, index) => index), 2, 10), [20, 21, 22, 23, 24])
})

test('next_sort reverses the active key and starts new keys ascending', () => {
  assert.deepEqual(next_sort('name', 'asc', 'name'), { key: 'name', direction: 'desc' })
  assert.deepEqual(next_sort('name', 'desc', 'size'), { key: 'size', direction: 'asc' })
})

test('type_label formats folders, extensions and extensionless files', () => {
  assert.equal(type_label({ is_dir: true, ext: '' }), 'Ordner')
  assert.equal(type_label({ is_dir: false, ext: '.mp4' }), 'MP4-Datei')
  assert.equal(type_label({ is_dir: false, ext: '' }), 'Datei')
})

test('size_label hides folders and missing sizes, then formats file sizes', () => {
  assert.equal(size_label({ is_dir: true, size: null }), '')
  assert.equal(size_label({ is_dir: false, size: 1536 }), '1,5 KB')
})

test('date_label hides missing modification dates', () => {
  assert.equal(date_label({ modified_at: null }), '')
})
