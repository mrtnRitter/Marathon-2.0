import assert from 'node:assert/strict'
import test from 'node:test'
import { module_entry_matches, module_filter_counts, module_has_visible_entries, owner_label } from '../src/lib/module_filters.ts'

const user = { id: 'user-1', is_admin: false }
const admin = { id: 'admin-1', is_admin: true }

test('all includes owned, shared, and unshared entries', () => {
  assert.equal(module_entry_matches({ owner_id: user.id, shared: false }, 'all', user), true)
  assert.equal(module_entry_matches({ owner_id: 'user-2', shared: true }, 'all', user), true)
})

test('own matches the current user and treats ownerless admin entries as owned', () => {
  assert.equal(module_entry_matches({ owner_id: user.id, shared: false }, 'own', user), true)
  assert.equal(module_entry_matches({ owner_id: null, shared: false }, 'own', user), false)
  assert.equal(module_entry_matches({ owner_id: null, shared: false }, 'own', admin), true)
  assert.equal(module_entry_matches({ owner_id: 'user-1', shared: false }, 'own', admin), false)
})

test('non-admins treat every visible foreign entry as shared with them', () => {
  assert.equal(module_entry_matches({ owner_id: 'user-2', shared: false }, 'shared_with_me', user), true)
  assert.equal(module_entry_matches({ owner_id: user.id, shared: true }, 'shared_with_me', user), false)
})

test('admins only match foreign entries with an explicit share', () => {
  assert.equal(module_entry_matches({ owner_id: 'user-2', shared: true }, 'shared_with_me', admin), true)
  assert.equal(module_entry_matches({ owner_id: 'user-2', shared: false }, 'shared_with_me', admin), false)
  assert.equal(module_entry_matches({ owner_id: null, shared: true }, 'shared_with_me', admin), false)
})

test('shared by me requires both ownership and a share', () => {
  assert.equal(module_entry_matches({ owner_id: user.id, shared: true }, 'shared_by_me', user), true)
  assert.equal(module_entry_matches({ owner_id: user.id, shared: false }, 'shared_by_me', user), false)
  assert.equal(module_entry_matches({ owner_id: 'user-2', shared: true }, 'shared_by_me', user), false)
  assert.equal(module_entry_matches({ owner_id: null, shared: true }, 'shared_by_me', admin), true)
})

test('filter counts include presets and profiles passed together', () => {
  const entries = [
    { owner_id: user.id, shared: false },
    { owner_id: 'user-2', shared: true },
    { owner_id: 'user-3', shared: false },
  ]
  assert.deepEqual(module_filter_counts(entries, user), {
    all: 3,
    own: 1,
    shared_with_me: 2,
    shared_by_me: 0,
  })
})

test('module visibility includes profile-only modules under matching filters', () => {
  const profile = { owner_id: 'user-2', shared: false }
  assert.equal(module_has_visible_entries([], [profile], 'all', user), true)
  assert.equal(module_has_visible_entries([], [profile], 'shared_with_me', user), true)
  assert.equal(module_has_visible_entries([], [profile], 'own', user), false)
})

test('admins exclude modules with no own entries from the own filter', () => {
  const foreign_entry = { owner_id: 'user-2', shared: true }
  assert.equal(module_has_visible_entries([foreign_entry], [], 'own', admin), false)
})

test('owner label prefers the display name, then email, then Server', () => {
  assert.equal(owner_label({ display_name: 'Eva', email: 'e@x' }), 'Eva')
  assert.equal(owner_label({ display_name: '', email: 'e@x' }), 'e@x')
  assert.equal(owner_label(null), 'Server')
})
