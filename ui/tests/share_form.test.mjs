import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import {
  added_level,
  build_shares,
  cycle_index,
  share_filter_items,
  share_filter_visible,
  share_levels_for,
  save_share_changes,
  suggest_users,
  visible_share_users,
} from '../src/lib/share_form.ts'

const levels = ['view', 'use', 'edit']
const directory = Array.from({ length: 10 }, (_, index) => ({
  id: `user_${index}`,
  email: `person${index}@example.com`,
  display_name: index === 0 ? 'Alice Smith' : `Person ${index}`,
}))

test('share_levels_for offers workflow levels and only use for presets', () => {
  assert.deepEqual(share_levels_for('workflow'), ['view', 'use', 'edit'])
  assert.deepEqual(share_levels_for('preset'), ['use'])
})

test('build_shares puts All first and preserves the given user order', () => {
  assert.deepEqual(build_shares('use', ['user_b', 'user_a'], { user_a: 'view', user_b: 'edit' }, null), [
    { user_id: null, access: 'use' },
    { user_id: 'user_b', access: 'edit' },
    { user_id: 'user_a', access: 'view' },
  ])
})

test('build_shares omits the owner and users without an access level', () => {
  assert.deepEqual(build_shares('', ['owner', 'private_user', 'shared_user'], {
    owner: 'edit', private_user: undefined, shared_user: 'view',
  }, 'owner'), [{ user_id: 'shared_user', access: 'view' }])
})

test('share_filter_items counts users by access without history', () => {
  assert.deepEqual(share_filter_items(levels, ['a', 'b', 'c', 'owner'], {
    a: 'view', b: 'use', c: 'view', owner: 'edit',
  }, 'owner'), [
    { id: 'all', label: 'Alle', color: 'var(--text-muted)', count: 3 },
    { id: 'view', label: 'Ansicht', color: 'var(--accent)', count: 2 },
    { id: 'use', label: 'Verwendung', color: 'var(--accent)', count: 1 },
    { id: 'edit', label: 'Bearbeitung', color: 'var(--accent)', count: 0 },
  ])
})

test('share_filter_items has no history filter and excludes the owner', () => {
  assert.deepEqual(share_filter_items(['use'], ['owner', 'shared'], {
    owner: 'use', shared: 'edit',
  }, 'owner'), [
    { id: 'all', label: 'Alle', color: 'var(--text-muted)', count: 1 },
    { id: 'use', label: 'Verwendung', color: 'var(--accent)', count: 0 },
  ])
})

test('visible_share_users filters by access and always excludes owner or missing access', () => {
  const order = ['owner', 'a', 'b', 'private']
  const access = { owner: 'view', a: 'view', b: 'use' }
  assert.deepEqual(visible_share_users(order, access, 'all', 'owner'), ['a', 'b'])
  assert.deepEqual(visible_share_users(order, access, 'view', 'owner'), ['a'])
})

test('suggest_users matches display names or email without case sensitivity and limits to eight', () => {
  assert.deepEqual(suggest_users(directory, 'PeRsOn', new Set()).map(user => user.id), [
    'user_0', 'user_1', 'user_2', 'user_3', 'user_4', 'user_5', 'user_6', 'user_7',
  ])
  assert.deepEqual(suggest_users(directory, 'ALICE', new Set()).map(user => user.id), ['user_0'])
})

test('suggest_users excludes existing users and returns no results for blank text', () => {
  assert.deepEqual(suggest_users(directory, 'person', new Set(['user_0', 'user_1']), 2).map(user => user.id), ['user_2', 'user_3'])
  assert.deepEqual(suggest_users(directory, '   ', new Set()), [])
})

test('cycle_index moves forward and backward and wraps around', () => {
  assert.equal(cycle_index(-1, 3, false), 0)
  assert.equal(cycle_index(-1, 3, true), 2)
  assert.equal(cycle_index(2, 3, false), 0)
  assert.equal(cycle_index(0, 3, true), 2)
  assert.equal(cycle_index(1, 3, true), 0)
})

test('cycle_index returns -1 for an empty list', () => {
  assert.equal(cycle_index(-1, 0, false), -1)
  assert.equal(cycle_index(0, 0, true), -1)
})

test('added_level uses the lowest offered level for All', () => {
  assert.equal(added_level('all', levels), 'view')
  assert.equal(added_level('all', ['use']), 'use')
})

test('added_level uses a selected level when it is offered', () => {
  assert.equal(added_level('edit', levels), 'edit')
  assert.equal(added_level('use', ['use']), 'use')
})

test('added_level falls back to the lowest offered level for an unavailable filter', () => {
  assert.equal(added_level('edit', ['use']), 'use')
})


test('save_share_changes saves owner before shares when the owner changes', async () => {
  const calls = []
  const shares = [{ user_id: 'user_a', access: 'view' }]
  await save_share_changes({
    set_owner: async user_id => { calls.push(['owner', user_id]) },
    set_shares: async value => { calls.push(['shares', value]) },
  }, { change_owner: true, owner_id: 'owner_a', shares })
  assert.deepEqual(calls, [['owner', 'owner_a'], ['shares', shares]])
})

test('save_share_changes saves only shares when the owner is unchanged', async () => {
  const calls = []
  const shares = [{ user_id: null, access: 'use' }]
  await save_share_changes({
    set_owner: async user_id => { calls.push(['owner', user_id]) },
    set_shares: async value => { calls.push(['shares', value]) },
  }, { change_owner: false, owner_id: 'owner_a', shares })
  assert.deepEqual(calls, [['shares', shares]])
})

test('save_share_changes propagates owner errors and skips shares', async () => {
  const calls = []
  const error = new Error('owner failed')
  await assert.rejects(save_share_changes({
    set_owner: async user_id => { calls.push(['owner', user_id]); throw error },
    set_shares: async value => { calls.push(['shares', value]) },
  }, { change_owner: true, owner_id: null, shares: [] }), error)
  assert.deepEqual(calls, [['owner', null]])
})

test('save_share_changes propagates share errors after owner succeeds', async () => {
  const calls = []
  const error = new Error('shares failed')
  await assert.rejects(save_share_changes({
    set_owner: async user_id => { calls.push(['owner', user_id]) },
    set_shares: async value => { calls.push(['shares', value]); throw error },
  }, { change_owner: true, owner_id: 'owner_a', shares: [] }), error)
  assert.deepEqual(calls, [['owner', 'owner_a'], ['shares', []]])
})

test('share filters are visible only with multiple levels', () => {
  assert.equal(share_filter_visible(['use']), false)
  assert.equal(share_filter_visible(['view', 'use', 'edit']), true)
})

test('preset panel contains no unreachable share dialog', () => {
  const panel = readFileSync(new URL('../src/features/presets/PresetPanel.tsx', import.meta.url), 'utf8')
  assert.doesNotMatch(panel, /\b(?:ShareDialog|share_open|set_share_open)\b/)
})
