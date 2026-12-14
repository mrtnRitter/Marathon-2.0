import assert from 'node:assert/strict'
import test from 'node:test'
import {
  cache_key,
  default_title,
  initial_folder,
  is_dimmed,
  is_hidden,
  list_message,
  open_action,
} from '../src/lib/file_dialog.ts'

const server = { name: 'NAS', address: 'nas' }
const directory = { name: 'Media', path: '\\\\nas\\media', is_dir: true, size: null, modified_at: null, ext: '' }
const backup = { name: 'archive.mbak', path: '\\\\nas\\archive.mbak', is_dir: false, size: 1, modified_at: null, ext: '.mbak' }
const text_file = { name: 'notes.txt', path: '\\\\nas\\notes.txt', is_dir: false, size: 1, modified_at: null, ext: '.txt' }

test('default_title selects the German title for each mode', () => {
  assert.equal(default_title('folder'), 'Ordner wählen')
  assert.equal(default_title('file'), 'Datei wählen')
})

test('initial_folder trims the path and accepts only configured servers', () => {
  assert.equal(initial_folder('', [server]), null)
  assert.equal(initial_folder('  \\\\nas\\media  ', [server]), '\\\\nas\\media')
  assert.equal(initial_folder('D:\\x', [server]), null)
  assert.equal(initial_folder('\\\\unknown\\share', [server]), null)
})

test('is_hidden hides non-matching files only in filtered file mode', () => {
  assert.equal(is_hidden(text_file, 'file', ['.mbak']), true)
  assert.equal(is_hidden(backup, 'file', ['.mbak']), false)
  assert.equal(is_hidden({ ...backup, name: 'archive.MBAK', ext: '.MBAK' }, 'file', ['.mbak']), false)
  assert.equal(is_hidden(directory, 'file', ['.mbak']), false)
  assert.equal(is_hidden(text_file, 'folder', ['.mbak']), false)
  assert.equal(is_hidden(text_file, 'file', []), false)
})

test('is_dimmed disables non-selectable files but not folders or accepted extensions', () => {
  assert.equal(is_dimmed(text_file, 'folder', []), true)
  assert.equal(is_dimmed(directory, 'folder', []), false)
  assert.equal(is_dimmed(backup, 'file', ['.mbak']), false)
  assert.equal(is_dimmed(text_file, 'file', ['.mbak']), true)
})

test('open_action chooses navigation or selection only for usable marks', () => {
  assert.equal(open_action(null, []), null)
  assert.equal(open_action(directory, []), 'open')
  assert.equal(open_action(backup, ['.mbak']), 'select')
  assert.equal(open_action(text_file, ['.mbak']), null)
})

test('list_message reports each state in precedence order', () => {
  const base = { loading: false, error: null, has_listing: true, server_count: 1, entry_count: 2, shown_count: 2 }
  assert.equal(list_message({ ...base, loading: true, error: 'ignored' }), 'Lade …')
  assert.equal(list_message({ ...base, error: 'Fehler' }), 'Fehler')
  assert.equal(list_message({ ...base, has_listing: false, server_count: 0 }), null)
  assert.equal(list_message({ ...base, has_listing: false, server_count: 1 }), 'Links einen Dateiserver wählen')
  assert.equal(list_message({ ...base, entry_count: 0, shown_count: 0 }), 'Dieser Ordner ist leer')
  assert.equal(list_message({ ...base, entry_count: 2, shown_count: 0 }), 'Keine passenden Einträge')
  assert.equal(list_message(base), null)
})

test('cache_key normalizes separators, trailing separators and German casing', () => {
  assert.equal(cache_key('\\\\NAS\\Media\\'), '\\\\nas\\media')
})

test('cache_key preserves the root separator', () => {
  assert.equal(cache_key('/'), '\\')
})
