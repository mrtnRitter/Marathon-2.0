import assert from 'node:assert/strict'
import test from 'node:test'
import {
  edit_range,
  match_placeholders,
  move_caret,
  pattern_parts,
  replace_placeholder,
} from '../src/lib/pattern_input.ts'

test('pattern parts decode escaped braces and recognize manually typed keys, even unknown ones', () => {
  assert.deepEqual(pattern_parts('{{{name}}}/{metadata_key}'), [
    { kind: 'text', text: '{', start: 0, end: 2 },
    { kind: 'placeholder', text: 'name', start: 2, end: 8 },
    { kind: 'text', text: '}', start: 8, end: 10 },
    { kind: 'text', text: '/', start: 10, end: 11 },
    { kind: 'placeholder', text: 'metadata_key', start: 11, end: 25 },
  ])
})

test('unfinished and invalid placeholders remain editable text', () => {
  assert.deepEqual(pattern_parts('{Name}/{foo'), [
    { kind: 'text', text: '{Name}/{foo', start: 0, end: 11 },
  ])
})

test('matches only the beginning of a key, ignoring case and preserving order', () => {
  const keys = ['name', 'clip_name', 'name_short', 'ext']
  assert.deepEqual(match_placeholders(keys, 'Na'), ['name', 'name_short'])
  assert.deepEqual(match_placeholders(keys, ''), keys)
  assert.deepEqual(match_placeholders(keys, 'z'), [])
})

test('inserts at the selection and places the caret after the placeholder', () => {
  assert.deepEqual(replace_placeholder('out/.mov', 4, 4, 'name'), { value: 'out/{name}.mov', caret: 10 })
  assert.deepEqual(replace_placeholder('out/clip.mov', 4, 8, 'name'), { value: 'out/{name}.mov', caret: 10 })
})

test('replaces an existing placeholder without changing its neighbours', () => {
  assert.deepEqual(replace_placeholder('{name}.{ext}', 0, 6, 'custom'), { value: '{custom}.{ext}', caret: 8 })
})

test('placeholders are atomic for caret movement, selection, and typing', () => {
  const parts = pattern_parts('x{name}{ext}y')
  assert.equal(move_caret(parts, 1, 1), 5)
  assert.equal(move_caret(parts, 5, 1), 8)
  assert.equal(move_caret(parts, 8, -1), 5)
  assert.equal(move_caret(parts, 5, -1), 1)
  assert.deepEqual(edit_range(parts, 2, 7), { start: 1, end: 12 })
  assert.deepEqual(edit_range(parts, 3, 3), { start: 7, end: 7 })
  assert.deepEqual(edit_range(parts, 2, 2), { start: 1, end: 1 })
})

test('backspace immediately after a placeholder removes exactly that placeholder', () => {
  const value = 'x{name}{ext}y'
  const { start, end } = edit_range(pattern_parts(value), 4, 5)
  assert.equal(value.slice(0, start) + value.slice(end), 'x{ext}y')
})

test('escaped braces stay literal and retain their storage offsets on edits', () => {
  const parts = pattern_parts('{{name}}/{ext}')
  assert.deepEqual(edit_range(parts, 1, 5), { start: 2, end: 6 })
  assert.deepEqual(edit_range(parts, 5, 6), { start: 6, end: 8 })
  assert.deepEqual(edit_range(parts, 7, 7), { start: 9, end: 9 })
})
