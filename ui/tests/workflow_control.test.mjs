import assert from 'node:assert/strict'
import test from 'node:test'
import {
  can_pause_workflow,
  can_start_workflow,
  can_stop_workflow,
  open_asset_count,
  stop_confirm_text,
  stop_panel_title,
  workflow_action_message,
  workflow_cancel_action_icon,
  workflow_cancel_action_label,
  workflow_cancel_back_label,
  workflow_cancel_confirm_label,
} from '../src/lib/workflow_control.ts'

const workflow = (overrides = {}) => ({
  active: false,
  pausing: false,
  paused: false,
  asset_counts: { pending: 2, in_progress: 3, on_hold: 4, done: 5, failed: 6, cancelled: 7 },
  ...overrides,
})

test('workflow actions reflect active, pausing, and paused states', () => {
  assert.equal(can_start_workflow(workflow()), true)
  assert.equal(can_start_workflow(workflow({ active: true })), false)
  assert.equal(can_pause_workflow(workflow()), false)
  assert.equal(can_pause_workflow(workflow({ active: true })), true)
  assert.equal(can_stop_workflow(workflow()), false)
  assert.equal(can_stop_workflow(workflow({ active: true })), true)
  assert.equal(can_stop_workflow(workflow({ pausing: true })), true)
  assert.equal(can_stop_workflow(workflow({ paused: true })), true)
})

test('open_asset_count sums pending, in-progress, and on-hold assets', () => {
  assert.equal(open_asset_count([workflow()]), 9)
  assert.equal(open_asset_count([workflow(), workflow({ asset_counts: { pending: 1, in_progress: 2, on_hold: 3 } })]), 15)
  assert.equal(open_asset_count([]), 0)
})

test('workflow cancellation action and confirmation use singular and plural wording', () => {
  assert.equal(workflow_cancel_action_label, 'Abbrechen')
  assert.equal(workflow_cancel_action_icon, 'jobs-cancel-red')
  assert.equal(workflow_cancel_back_label, 'Zurück')
  assert.equal(workflow_cancel_confirm_label(1), 'Workflow abbrechen')
  assert.equal(workflow_cancel_confirm_label(2), 'Workflows abbrechen')
  assert.equal(stop_panel_title(1), 'Workflow abbrechen?')
  assert.equal(stop_panel_title(0), 'Workflows abbrechen?')
  assert.equal(stop_panel_title(2), 'Workflows abbrechen?')
})

test('stop_confirm_text explains immediate cancellation in singular and plural', () => {
  assert.equal(stop_confirm_text(1), '1 Asset wird sofort abgebrochen und muss dem Workflow neu zugeführt werden.')
  assert.equal(stop_confirm_text(0), '0 Assets werden sofort abgebrochen und müssen dem Workflow neu zugeführt werden.')
  assert.equal(stop_confirm_text(3), '3 Assets werden sofort abgebrochen und müssen dem Workflow neu zugeführt werden.')
})

test('workflow_action_message uses requested start, pause, and stop wording', () => {
  assert.equal(workflow_action_message('start', 1), 'Workflow gestartet')
  assert.equal(workflow_action_message('start', 2), '2 Workflows gestartet')
  assert.equal(workflow_action_message('pause', 1), 'Workflow pausiert')
  assert.equal(workflow_action_message('pause', 1, true), 'Workflow wird pausiert')
  assert.equal(workflow_action_message('pause', 3), '3 Workflows pausiert')
  assert.equal(workflow_action_message('pause', 3, true), '3 Workflows pausiert')
  assert.equal(workflow_action_message('stop', 1), 'Workflow abgebrochen')
  assert.equal(workflow_action_message('stop', 2), '2 Workflows abgebrochen')
})
