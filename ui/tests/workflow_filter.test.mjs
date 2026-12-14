import assert from 'node:assert/strict'
import test from 'node:test'
import { matches_workflow_filter, workflow_filter_items } from '../src/lib/workflow_filter.ts'

const workflow = (overrides = {}) => ({
  active: false,
  pausing: false,
  paused: false,
  schedule: null,
  asset_counts: { pending: 0, in_progress: 0, on_hold: 0, done: 0, failed: 0, cancelled: 0 },
  shared: false,
  ...overrides,
})

test('all matches active and inactive workflows', () => {
  assert.equal(matches_workflow_filter(workflow({ active: true }), 'all'), true)
  assert.equal(matches_workflow_filter(workflow(), 'all'), true)
})

test('active includes active and pausing workflows only', () => {
  assert.equal(matches_workflow_filter(workflow({ active: true }), 'active'), true)
  assert.equal(matches_workflow_filter(workflow({ active: true, pausing: true }), 'active'), true)
  assert.equal(matches_workflow_filter(workflow({ paused: true }), 'active'), false)
})

test('inactive includes paused and stopped workflows only', () => {
  assert.equal(matches_workflow_filter(workflow({ paused: true }), 'inactive'), true)
  assert.equal(matches_workflow_filter(workflow(), 'inactive'), true)
  assert.equal(matches_workflow_filter(workflow({ active: true }), 'inactive'), false)
})

test('scheduled matches workflows with a schedule', () => {
  assert.equal(matches_workflow_filter(workflow({ schedule: { every: 1 } }), 'scheduled'), true)
  assert.equal(matches_workflow_filter(workflow(), 'scheduled'), false)
})

test('failed matches workflows with failed assets', () => {
  assert.equal(matches_workflow_filter(workflow({ asset_counts: { failed: 1 } }), 'failed'), true)
  assert.equal(matches_workflow_filter(workflow(), 'failed'), false)
})

test('shared matches only explicitly shared workflows', () => {
  assert.equal(matches_workflow_filter(workflow({ shared: true }), 'shared'), true)
  assert.equal(matches_workflow_filter(workflow(), 'shared'), false)
})

test('workflow_filter_items preserves order, labels, colors, and counts', () => {
  const workflows = [
    workflow({ active: true, pausing: true, schedule: { every: 1 }, shared: true, asset_counts: { failed: 2 } }),
    workflow({ paused: true }),
    workflow(),
  ]
  assert.deepEqual(workflow_filter_items(workflows), [
    { id: 'all', label: 'Alle', color: 'var(--text-muted)', count: 3 },
    { id: 'active', label: 'aktiv', color: 'var(--status-done)', count: 1 },
    { id: 'inactive', label: 'nicht aktiv', color: 'var(--status-offline)', count: 2 },
    { id: 'scheduled', label: 'geplant', color: 'var(--status-pending)', count: 1 },
    { id: 'failed', label: 'mit Fehlern', color: 'var(--status-failed)', count: 1 },
    { id: 'shared', label: 'geteilt', color: 'var(--accent)', count: 1 },
  ])
})
