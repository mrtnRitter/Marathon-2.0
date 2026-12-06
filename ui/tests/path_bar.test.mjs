import assert from 'node:assert/strict'
import test from 'node:test'
import {
  completion_text,
  enter_action,
  move_highlight,
  starts_path_edit,
} from '../src/lib/path_bar.ts'

const entry = (name, path, is_dir = false, ext = '') => ({
  name, path, is_dir, size: null, modified_at: null, ext,
})

test('starts_path_edit recognizes only unmodified Ctrl+L and Alt+D', () => {
  assert.equal(starts_path_edit({ key: 'l', ctrlKey: true, altKey: false, metaKey: false, shiftKey: false }), true)
  assert.equal(starts_path_edit({ key: 'D', ctrlKey: false, altKey: true, metaKey: false, shiftKey: false }), true)
  assert.equal(starts_path_edit({ key: 'L', ctrlKey: true, altKey: false, metaKey: false, shiftKey: false }), true)
  assert.equal(starts_path_edit({ key: 'L', ctrlKey: true, altKey: false, metaKey: false, shiftKey: true }), false)
  assert.equal(starts_path_edit({ key: 'u', ctrlKey: false, altKey: false, metaKey: false, shiftKey: false }), false)
  assert.equal(starts_path_edit({ key: 'l', ctrlKey: true, altKey: false, metaKey: true, shiftKey: false }), false)
})

test('move_highlight handles empty lists and both boundaries', () => {
  assert.equal(move_highlight(0, 0, 1), -1)
  assert.equal(move_highlight(-1, 3, 1), 0)
  assert.equal(move_highlight(1, 3, 1), 2)
  assert.equal(move_highlight(2, 3, 1), 2)
  assert.equal(move_highlight(0, 3, -1), -1)
  assert.equal(move_highlight(-1, 3, -1), -1)
  assert.equal(move_highlight(2, 3, -1), 1)
})

test('completion_text appends a separator only for folders', () => {
  assert.equal(completion_text(entry('Folder', '\\\\nas\\share\\Folder', true)), '\\\\nas\\share\\Folder\\')
  assert.equal(completion_text(entry('Film', '\\\\nas\\share\\Film.mov', false)), '\\\\nas\\share\\Film.mov')
})

test('enter_action navigates marked folders and chooses only selectable marked files', () => {
  const folder = entry('Folder', '\\\\nas\\share\\Folder', true)
  const file = entry('Film', '\\\\nas\\share\\Film.mov', false, '.mov')
  assert.deepEqual(enter_action('', folder, [], 'file', []), { kind: 'navigate', path: folder.path })
  assert.deepEqual(enter_action('', file, [], 'file', ['.mov']), { kind: 'choose', path: file.path })
  assert.equal(enter_action('', file, [], 'folder', ['.mov']), null)
  assert.equal(enter_action('', entry('Other', file.path, false, '.txt'), [], 'file', ['.mov']), null)
})

test('enter_action normalizes typed folders and resolves matching entries case-insensitively', () => {
  const folder = entry('Folder', '\\\\nas\\share\\Folder', true)
  const normalized_folder = '\\\\nas\\share\\Folder'
  assert.deepEqual(enter_action('  //nas/share/Folder\\  ', null, [folder], 'folder', []), { kind: 'navigate', path: folder.path })
  assert.deepEqual(enter_action(' //NAS/share/NewFolder/ ', null, [], 'folder', []), { kind: 'navigate', path: '\\\\NAS\\share\\NewFolder' })
  assert.deepEqual(enter_action(` ${normalized_folder.toUpperCase()} `, null, [folder], 'folder', []), { kind: 'navigate', path: folder.path })
})

test('enter_action chooses typed files only in file mode and when selectable', () => {
  const file = entry('Film.mov', '\\\\nas\\share\\Film.mov', false, '.mov')
  const blocked = entry('Text.txt', '\\\\nas\\share\\Text.txt', false, '.txt')
  assert.deepEqual(enter_action(file.path.toUpperCase(), null, [file], 'file', ['.mov']), { kind: 'choose', path: file.path })
  assert.equal(enter_action(file.path, null, [file], 'folder', ['.mov']), null)
  assert.equal(enter_action(blocked.path, null, [blocked], 'file', ['.mov']), null)
})

test('enter_action ignores empty input and navigates unknown non-empty paths', () => {
  assert.equal(enter_action('  ', null, [], 'file', []), null)
  assert.deepEqual(enter_action('  //nas/share/unknown/  ', null, [], 'file', []), { kind: 'navigate', path: '\\\\nas\\share\\unknown' })
})
