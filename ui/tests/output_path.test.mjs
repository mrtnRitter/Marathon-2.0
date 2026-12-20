import assert from 'node:assert/strict'
import test from 'node:test'
import { display_pattern, output_path_label, pinned_container, shorten_path } from '../src/lib/output_path.ts'

const unc_path = '\\\\10.0.77.11\\Ingest\\2026\\Projekt\\Proxy\\name_profil.mp4'

test('display_pattern marks placeholders and unescapes literal braces', () => {
  assert.equal(display_pattern('{name}_{ausgang}'), '<name>_<ausgang>')
  assert.equal(display_pattern('a{{b}}'), 'a{b}')
})

test('output_path_label joins the folder and displayed filename', () => {
  assert.equal(
    output_path_label('\\\\10.0.77.11\\Ingest\\Proxy\\', '{name}_{profil}', 'MP4'),
    '\\\\10.0.77.11\\Ingest\\Proxy\\<name>_<profil>.mp4',
  )
  assert.equal(output_path_label('/mnt/a', 'x', null), '/mnt/a/x')
  assert.equal(output_path_label('  ', 'x', 'mp4'), '')
  assert.equal(output_path_label('D:\\{ausgang}', '', 'mov'), 'D:\\<ausgang>\\.mov')
})

test('shorten_path keeps the UNC root and the longest suffix that fits', () => {
  assert.equal(shorten_path(unc_path, (text) => text.length <= 54), unc_path)
  assert.equal(shorten_path(unc_path, (text) => text.length <= 50), '\\\\10.0.77.11\\Ingest\\...\\Proxy\\name_profil.mp4')
  assert.equal(shorten_path(unc_path, (text) => text.length <= 40), '\\\\10.0.77.11\\Ingest\\...\\name_profil.mp4')
  assert.equal(shorten_path(unc_path, (text) => text.length <= 20), '\\\\10.0.77.11\\Ingest\\...\\name_profil.mp4')
})

test('shorten_path preserves POSIX separators and paths without a middle to remove', () => {
  assert.equal(shorten_path('/mnt/media/production/project/proxy/c.mp4', (text) => text.length <= 30), '/mnt/media/.../proxy/c.mp4')
  assert.equal(shorten_path('D:\\Ingest\\f.mov', () => false), 'D:\\Ingest\\f.mov')
})

test('pinned_container uses the referenced revision instead of the latest profile', () => {
  const reference = { id: 'p', revision: 1 }
  const profiles = [{ id: 'p', revision: 2, values: { container: 'MOV' } }]
  const revisions = { 'p:1': { container: 'MP4' } }
  assert.equal(pinned_container(reference, profiles, revisions), 'MP4')
  assert.equal(pinned_container(reference, profiles, {}), null)
  assert.equal(pinned_container({ ...reference, revision: 2 }, profiles, { 'p:2': { container: 'MP4' } }), 'MOV')
})
