import assert from 'node:assert/strict'
import test from 'node:test'
import { workflow_form_changed } from '../src/lib/workflow_form_changes.ts'

const workflow = {
  id: 'workflow-1',
  owner: null,
  access: 'edit',
  name: 'Rendern',
  description: 'Videodateien rendern',
  active: false,
  pausing: false,
  paused: false,
  shared: false,
  issues: [],
  version: 1,
  schedule: { every: 2, unit: 'hours', start: '2026-12-29T08:00', next_run_at: '2026-12-29T10:00' },
  asset_counts: {},
}

const form = {
  name: workflow.name,
  description: workflow.description,
  schedule: { every: workflow.schedule.every, unit: workflow.schedule.unit, start: workflow.schedule.start },
}

test('unchanged workflow form is not changed', () => {
  assert.equal(workflow_form_changed(form, workflow), false)
})

test('changed workflow name is detected', () => {
  assert.equal(workflow_form_changed({ ...form, name: 'Rendern neu' }, workflow), true)
})

test('reverted workflow name is no longer changed', () => {
  const changed = { ...form, name: 'Rendern neu' }
  const reverted = { ...changed, name: workflow.name }
  assert.equal(workflow_form_changed(reverted, workflow), false)
})

test('changed workflow schedule is detected', () => {
  assert.equal(workflow_form_changed({ ...form, schedule: { ...form.schedule, every: 3 } }, workflow), true)
})
