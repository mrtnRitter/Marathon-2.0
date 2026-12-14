import assert from 'node:assert/strict'
import test from 'node:test'
import { build_file_server_settings } from '../src/lib/file_server_credentials.ts'

test('existing password is left unchanged when the password field is blank', () => {
  assert.deepEqual(build_file_server_settings([
    { name: 'Media', address: '\\\\srv\\media', username: 'ACME\\editor', has_password: true, password: '' },
  ]), [
    { name: 'Media', address: '\\\\srv\\media', username: 'ACME\\editor' },
  ])
})

test('new password is included in the settings payload', () => {
  assert.deepEqual(build_file_server_settings([
    { name: 'Media', address: '\\\\srv\\media', username: 'editor', has_password: false, password: 'new-secret' },
  ]), [
    { name: 'Media', address: '\\\\srv\\media', username: 'editor', password: 'new-secret' },
  ])
})

test('empty password is included when deleting a saved password', () => {
  assert.deepEqual(build_file_server_settings([
    { name: 'Media', address: '\\\\srv\\media', username: 'editor', has_password: true, password: '', clear_password: true },
  ]), [
    { name: 'Media', address: '\\\\srv\\media', username: 'editor', password: '' },
  ])
})

test('empty username is sent without a password to clear both credentials', () => {
  assert.deepEqual(build_file_server_settings([
    { name: 'Media', address: '\\\\srv\\media', username: '  ', has_password: true, password: 'ignored-secret' },
  ]), [
    { name: 'Media', address: '\\\\srv\\media', username: '' },
  ])
})
