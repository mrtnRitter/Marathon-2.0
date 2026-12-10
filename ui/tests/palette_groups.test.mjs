import assert from 'node:assert/strict'
import test from 'node:test'
import { is_category_open, parse_collapsed, toggle_category } from '../src/lib/palette_groups.ts'

test('parse_collapsed accepts only unique strings from JSON arrays', () => {
  assert.deepEqual(parse_collapsed(null), [])
  assert.deepEqual(parse_collapsed('kaputt'), [])
  assert.deepEqual(parse_collapsed('{"a":1}'), [])
  assert.deepEqual(parse_collapsed('["A","A",3,"B"]'), ['A', 'B'])
})

test('toggle_category removes an existing category and appends a missing one', () => {
  assert.deepEqual(toggle_category(['A', 'B'], 'A'), ['B'])
  assert.deepEqual(toggle_category(['B'], 'A'), ['B', 'A'])
})

test('is_category_open expands matching categories while search is active', () => {
  assert.equal(is_category_open([], 'A', ''), true)
  assert.equal(is_category_open(['A'], 'A', ''), false)
  assert.equal(is_category_open(['A'], 'A', ' match '), true)
  assert.equal(is_category_open(['A'], 'A', '  '), false)
})
