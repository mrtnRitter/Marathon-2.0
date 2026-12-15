import assert from 'node:assert/strict'
import test from 'node:test'
import { can_add_server, clean_servers, file_server_status, remove_file_server, upsert_file_server } from '../src/lib/file_servers.ts'

test('clean_servers trims both fields and removes rows with both fields empty', () => {
  assert.deepEqual(clean_servers([
    { name: ' A ', address: ' 10.0.77.11 ' },
    { name: '', address: ' ' },
    { name: 'B', address: '' },
  ]), [
    { name: 'A', address: '10.0.77.11' },
    { name: 'B', address: '' },
  ])
})

test('can_add_server allows at most twenty servers', () => {
  assert.equal(can_add_server(19), true)
  assert.equal(can_add_server(20), false)
})


test('upsert_file_server adds and replaces by original address without reordering other entries', () => {
  const first = { name: 'A', address: 'a.local', username: 'alpha' }
  const second = { name: 'B', address: 'b.local', username: 'beta' }
  const added = { name: 'C', address: 'c.local', username: 'gamma' }
  assert.deepEqual(upsert_file_server([first, second], null, added), [first, second, added])
  assert.deepEqual(upsert_file_server([first, second], 'b.local', added), [first, added])
})

test('remove_file_server removes the matching address and keeps other entries', () => {
  const servers = [
    { name: 'A', address: 'a.local', username: 'alpha' },
    { name: 'B', address: 'b.local', username: 'beta' },
  ]
  assert.deepEqual(remove_file_server(servers, 'a.local'), [servers[1]])
})

test('file_server_status maps reachability, pending, and missing results', () => {
  assert.deepEqual(file_server_status({ reachable: true, detail: 'Antwort erhalten' }), { label: 'bereit', tone: 'success' })
  assert.deepEqual(file_server_status({ reachable: false, detail: 'Zeitüberschreitung' }), { label: 'nicht erreichbar', tone: 'danger' })
  assert.deepEqual(file_server_status('pending'), { label: 'wird geprüft', tone: 'muted' })
  assert.deepEqual(file_server_status(null), { label: 'nicht geprüft', tone: 'muted' })
})
