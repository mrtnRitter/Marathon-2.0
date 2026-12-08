import assert from 'node:assert/strict'
import test from 'node:test'
import {
  can_go_back,
  can_go_forward,
  entry_label,
  mapped_drives,
  filter_entries,
  folder_choice,
  history_back,
  history_forward,
  history_push,
  icon_group,
  is_host_root,
  is_selectable,
  matches_filter,
  parent_path,
  parse_view,
  path_segments,
  local_path_segments,
  local_parent_path,
  path_input_source,
  server_for_path,
  sort_entries,
  status_text,
  suggestion_parent,
  suggestions,
  view_storage_key,
} from '../src/lib/file_browser.ts'

const entry = (name, path, is_dir = false, size = null, modified_at = null, ext = '') => ({
  name, path, is_dir, size, modified_at, ext,
})

test('matches_filter supports empty, substring, suffix and whole-name wildcards', () => {
  assert.equal(matches_filter('Film.MP4', ''), true)
  assert.equal(matches_filter('Film.MP4', '  '), true)
  assert.equal(matches_filter('Film.MP4', 'film'), true)
  assert.equal(matches_filter('Film.MP4', '.mp4'), true)
  assert.equal(matches_filter('Film.MP4', '.mp'), false)
  assert.equal(matches_filter('Film.MP4', 'F?lm.*'), true)
  assert.equal(matches_filter('Film.MP4', 'F*4'), true)
  assert.equal(matches_filter('Film.MP4', 'F?lm.MP?'), true)
  assert.equal(matches_filter('Film.MP4', 'F?lm.MP??'), false)
  assert.equal(matches_filter('a[1].txt', '[1]'), true)
  assert.equal(matches_filter('a1.txt', 'a[1]*'), false)
})

test('filter_entries preserves matching entry order and objects', () => {
  const entries = [{ name: 'Alpha' }, { name: 'beta' }, { name: 'Gamma' }]
  assert.deepEqual(filter_entries(entries, 'amm'), [entries[2]])
  assert.deepEqual(filter_entries(entries, ''), entries)
})

test('sort_entries keeps folders first and applies stable locale-aware sort keys', () => {
  const entries = [
    entry('file 10', 'f10', false, 4, '2024-01-02', '.mov'),
    entry('Folder 2', 'd2', true, null, null, ''),
    entry('file 2', 'f2', false, 4, '2024-01-02', '.MP4'),
    entry('Folder 10', 'd10', true, null, null, ''),
  ]
  assert.deepEqual(sort_entries(entries, 'name', 'asc').map(({ name }) => name), ['Folder 2', 'Folder 10', 'file 2', 'file 10'])
  assert.deepEqual(sort_entries(entries, 'name', 'desc').map(({ name }) => name), ['Folder 10', 'Folder 2', 'file 10', 'file 2'])
  assert.deepEqual(sort_entries(entries, 'size', 'asc').map(({ name }) => name), ['Folder 2', 'Folder 10', 'file 2', 'file 10'])
  assert.deepEqual(sort_entries(entries, 'ext', 'asc').map(({ name }) => name), ['Folder 2', 'Folder 10', 'file 10', 'file 2'])
  const measured = [entry('Small', 's', false, 2, '2024-01-01'), entry('Large', 'l', false, 10, '2024-03-01')]
  assert.deepEqual(sort_entries(measured, 'size', 'asc').map(({ name }) => name), ['Small', 'Large'])
  assert.deepEqual(sort_entries(measured, 'size', 'desc').map(({ name }) => name), ['Large', 'Small'])
  assert.deepEqual(sort_entries(measured, 'modified_at', 'asc').map(({ name }) => name), ['Small', 'Large'])
  assert.deepEqual(sort_entries(measured, 'modified_at', 'desc').map(({ name }) => name), ['Large', 'Small'])
  assert.notEqual(sort_entries(entries, 'name', 'asc'), entries)
  assert.deepEqual(entries.map(({ name }) => name), ['file 10', 'Folder 2', 'file 2', 'Folder 10'])
})

test('sort_entries puts null values last in either direction and breaks ties by name', () => {
  const entries = [
    entry('Zulu', 'z', false, null, null),
    entry('Beta', 'b', false, 5, '2024-02-01'),
    entry('Alpha', 'a', false, 5, '2024-02-01'),
  ]
  assert.deepEqual(sort_entries(entries, 'size', 'asc').map(({ name }) => name), ['Alpha', 'Beta', 'Zulu'])
  assert.deepEqual(sort_entries(entries, 'size', 'desc').map(({ name }) => name), ['Alpha', 'Beta', 'Zulu'])
  assert.deepEqual(sort_entries(entries, 'modified_at', 'desc').map(({ name }) => name), ['Alpha', 'Beta', 'Zulu'])
})

test('icon_group classifies all contracted extension groups case-insensitively', () => {
  const groups = {
    video: '.mp4 .mov .mxf .avi .mkv .m4v .mpg .mpeg .wmv .webm .mts .m2ts .ts .r3d .braw',
    audio: '.wav .mp3 .aac .m4a .flac .aif .aiff .ogg .wma .opus',
    image: '.jpg .jpeg .png .gif .tif .tiff .bmp .webp .heic .dpx .exr .svg .psd',
    document: '.txt .csv .json .pdf .doc .docx .xls .xlsx .ppt .pptx .rtf .md .xml .odt .ods .odp',
    archive: '.zip .7z .rar .tar .gz .tgz .bz2 .xz .mbak',
  }
  for (const [group, extensions] of Object.entries(groups)) {
    for (const ext of extensions.split(' ')) assert.equal(icon_group(entry('x', 'x', false, null, null, ext.toUpperCase())), group)
  }
  assert.equal(icon_group(entry('folder', 'folder', true, null, null, '.mp4')), 'folder')
  assert.equal(icon_group(entry('unknown', 'unknown', false, null, null, '.bin')), 'file')
})

test('is_host_root accepts only an UNC host root, with optional trailing separator', () => {
  assert.equal(is_host_root('\\\\Media-01'), true)
  assert.equal(is_host_root('\\\\Media-01\\'), true)
  assert.equal(is_host_root('//Media-01/'), true)
  assert.equal(is_host_root('\\\\Media-01\\Share'), false)
  assert.equal(is_host_root('Media-01'), false)
  assert.equal(is_host_root(null), false)
})

test('parent_path normalizes separators and follows UNC and ordinary parent rules', () => {
  assert.equal(parent_path('\\\\a'), null)
  assert.equal(parent_path('\\\\a\\'), null)
  assert.equal(parent_path('\\\\a\\s'), '\\\\a')
  assert.equal(parent_path('\\\\a\\s\\x'), '\\\\a\\s')
  assert.equal(parent_path('//a/s/x'), '\\\\a\\s')
  assert.equal(parent_path('C:\\folder\\item'), 'C:\\folder')
})

test('server_for_path matches UNC addresses case-insensitively', () => {
  const servers = [{ name: 'Media', address: 'nas-01' }, { name: 'Backup', address: 'NAS-02' }]
  assert.equal(server_for_path('\\\\NAS-01\\Share', servers), servers[0])
  assert.equal(server_for_path('//nas-02/', servers), servers[1])
  assert.equal(server_for_path('C:\\media', servers), null)
  assert.equal(server_for_path('\\\\unknown\\Share', servers), null)
})

test('path_segments returns cumulative UNC paths and friendly server labels', () => {
  const servers = [{ name: 'Media Server', address: 'a' }]
  assert.deepEqual(path_segments('\\\\a\\s\\x', servers), [
    { label: 'Media Server', path: '\\\\a' },
    { label: 's', path: '\\\\a\\s' },
    { label: 'x', path: '\\\\a\\s\\x' },
  ])
  assert.deepEqual(path_segments('\\\\unknown\\s', servers), [
    { label: '\\\\unknown', path: '\\\\unknown' },
    { label: 's', path: '\\\\unknown\\s' },
  ])
  assert.deepEqual(path_segments('C:\\folder', servers), [])
})

test('suggestion_parent returns only valid UNC parent paths', () => {
  assert.equal(suggestion_parent('\\\\host\\Share\\Pro'), '\\\\host\\Share')
  assert.equal(suggestion_parent('\\\\host\\Pro'), '\\\\host')
  assert.equal(suggestion_parent('\\\\host\\'), '\\\\host')
  assert.equal(suggestion_parent('relative\\Pro'), null)
  assert.equal(suggestion_parent('\\\\host'), null)
})

test('suggestions match the final segment, mode, order and 20-entry limit', () => {
  const entries = [entry('Project', 'p', true), entry('proxy.mov', 'v', false), entry('Program', 'o', true)]
  assert.deepEqual(suggestions('\\\\host\\Pro', entries, 'folder'), [entries[0], entries[2]])
  assert.deepEqual(suggestions('\\\\host\\PRO', entries, 'file'), [entries[0], entries[1], entries[2]])
  assert.deepEqual(suggestions('\\\\host\\x', entries, 'file'), [])
  const many = Array.from({ length: 25 }, (_, index) => entry(`item${index}`, String(index), true))
  assert.equal(suggestions('\\\\host\\', many, 'folder').length, 20)
})

test('history_push truncates forward history and avoids duplicate current paths', () => {
  const initial = { entries: [], index: -1 }
  const first = history_push(initial, '\\\\host')
  const second = history_push(first, '\\\\host\\share')
  assert.deepEqual(first, { entries: ['\\\\host'], index: 0 })
  assert.deepEqual(history_push(second, '\\\\host\\share'), second)
  const back = history_back(second)
  assert.deepEqual(history_push(back, '\\\\host\\other'), { entries: ['\\\\host', '\\\\host\\other'], index: 1 })
})

test('history_back and history_forward keep boundaries unchanged', () => {
  const initial = { entries: [], index: -1 }
  const history = { entries: ['a', 'b', 'c'], index: 1 }
  assert.deepEqual(history_back(initial), initial)
  assert.deepEqual(history_forward(initial), initial)
  assert.deepEqual(history_back(history), { entries: ['a', 'b', 'c'], index: 0 })
  assert.deepEqual(history_forward(history), { entries: ['a', 'b', 'c'], index: 2 })
  assert.deepEqual(history_back({ entries: ['a'], index: 0 }), { entries: ['a'], index: 0 })
  assert.deepEqual(history_forward({ entries: ['a'], index: 0 }), { entries: ['a'], index: 0 })
})

test('can_go_back and can_go_forward reflect history boundaries', () => {
  assert.equal(can_go_back({ entries: [], index: -1 }), false)
  assert.equal(can_go_forward({ entries: [], index: -1 }), false)
  assert.equal(can_go_back({ entries: ['a', 'b'], index: 1 }), true)
  assert.equal(can_go_forward({ entries: ['a', 'b'], index: 0 }), true)
  assert.equal(can_go_back({ entries: ['a'], index: 0 }), false)
  assert.equal(can_go_forward({ entries: ['a'], index: 0 }), false)
})

test('is_selectable applies folder and extension rules case-insensitively', () => {
  const folder = entry('Folder', 'f', true, null, null, '')
  const file = entry('Clip', 'c', false, 1, null, '.MP4')
  assert.equal(is_selectable(folder, 'folder'), true)
  assert.equal(is_selectable(file, 'folder'), false)
  assert.equal(is_selectable(folder, 'file'), false)
  assert.equal(is_selectable(file, 'file'), true)
  assert.equal(is_selectable(entry('x', 'x', false, 1, null, '.mov'), 'file', []), true)
  assert.equal(is_selectable(file, 'file', ['.mp4']), true)
  assert.equal(is_selectable(file, 'file', ['.mov']), false)
})

test('folder_choice prefers a marked folder and blocks unmarked host roots', () => {
  assert.equal(folder_choice('\\\\host\\Share', entry('Child', '\\\\host\\Share\\Child', true)), '\\\\host\\Share\\Child')
  assert.equal(folder_choice('\\\\host\\Share', entry('file', 'f', false)), '\\\\host\\Share')
  assert.equal(folder_choice('\\\\host', null), null)
  assert.equal(folder_choice(null, null), null)
  assert.equal(folder_choice('\\\\host\\Share', null), '\\\\host\\Share')
})

test('status_text localizes counts and reports truncation', () => {
  assert.deepEqual(status_text(1, 1, false), ['1 Eintrag'])
  assert.deepEqual(status_text(1250, 1250, false), ['1.250 Einträge'])
  assert.deepEqual(status_text(2, 10, false), ['2 von 10 Einträgen'])
  assert.deepEqual(status_text(0, 1, false), ['0 von 1 Einträgen'])
  assert.deepEqual(status_text(10000, 20000, true), ['10.000 von 20.000 Einträgen', 'Nur die ersten 10.000 Einträge angezeigt'])
})

test('view_storage_key and parse_view use the contracted storage values', () => {
  assert.equal(view_storage_key, 'marathon.file_dialog.view')
  assert.equal(parse_view('list'), 'list')
  assert.equal(parse_view('details'), 'details')
  assert.equal(parse_view(null), 'list')
  assert.equal(parse_view('grid'), 'list')
})


test('local_path_segments builds worker, drive and folder breadcrumbs', () => {
  assert.deepEqual(local_path_segments('', 'Rechner 1'), [
    { label: 'Rechner 1', path: '' },
  ])
  assert.deepEqual(local_path_segments('C:\\', 'Rechner 1'), [
    { label: 'Rechner 1', path: '' },
    { label: 'C:', path: 'C:\\' },
  ])
  assert.deepEqual(local_path_segments('D:\\Ingest\\Raw', 'Worker'), [
    { label: 'Worker', path: '' },
    { label: 'D:', path: 'D:\\' },
    { label: 'Ingest', path: 'D:\\Ingest' },
    { label: 'Raw', path: 'D:\\Ingest\\Raw' },
  ])
})

test('local_parent_path moves from a drive root to drive list and up one folder', () => {
  assert.equal(local_parent_path(''), null)
  assert.equal(local_parent_path('C:\\'), '')
  assert.equal(local_parent_path('C:\\Ingest'), 'C:\\')
  assert.equal(local_parent_path('C:\\Ingest\\Raw\\'), 'C:\\Ingest')
  assert.equal(local_parent_path('relative'), null)
  assert.equal(suggestion_parent('C:\\'), '')
  assert.equal(suggestion_parent('C:\\Ingest\\Raw'), 'C:\\Ingest')
})

test('path_input_source distinguishes local drive paths from UNC paths', () => {
  assert.equal(path_input_source('C:'), 'local')
  assert.equal(path_input_source('C:\\'), 'local')
  assert.equal(path_input_source('z:\\Assets\\Raw'), 'local')
  assert.equal(path_input_source('\\\\server\\share'), 'server')
  assert.equal(path_input_source('relative\\path'), null)
})

test('entry_label includes a mapped UNC path when available', () => {
  assert.equal(entry_label({ ...entry('Z:', 'Z:\\\\', false), unc: '\\\\srv\\share' }), 'Z: (\\\\srv\\share)')
  assert.equal(entry_label(entry('D:', 'D:\\\\', false)), 'D:')
})


test('mapped_drives extracts mapped drive roots and UNC paths', () => {
  const entries = [
    { ...entry('Z:', 'Z:\\', false), unc: '\\\\server\\share' },
    entry('D:', 'D:\\', false),
  ]
  assert.deepEqual(mapped_drives(entries), [
    { drive: 'Z:', unc: '\\\\server\\share' },
  ])
})
