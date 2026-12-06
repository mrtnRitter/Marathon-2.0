import assert from 'node:assert/strict'
import test from 'node:test'
import { can_add_server, clean_servers } from '../src/lib/file_servers.ts'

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
