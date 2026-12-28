import assert from 'node:assert/strict'
import test from 'node:test'
import { active_view, editor_view, workflow_view_tabs } from '../src/lib/workflow_view.ts'

test('workflow view tabs reflect edit access and asset count', () => {
  const editable = workflow_view_tabs(true, 3)
  assert.deepEqual(editable.map(({ id, label, icon }) => ({ id, label, icon })), [
    { id: 'monitor', label: 'Überwachen', icon: 'activity' },
    { id: 'edit', label: 'Bearbeiten', icon: 'pencil' },
    { id: 'assets', label: 'Assets', icon: 'files' },
  ])
  assert.equal(editable[0].count, undefined)
  assert.equal(editable[1].count, undefined)
  assert.equal(editable[2].count, 3)
  assert.deepEqual(workflow_view_tabs(false).map(({ id }) => id), ['monitor', 'assets'])
})

test('active workflow view uses the editor mode except on the assets tab', () => {
  assert.equal(active_view('assets', 'edit'), 'assets')
  assert.equal(active_view('modules', 'edit'), 'edit')
  assert.equal(active_view('modules', 'monitor'), 'monitor')
})

test('editor_view keeps the editor visible only on modules', () => {
  assert.deepEqual(editor_view('modules', 'monitor'), { visible: true, mode: 'monitor' })
  assert.deepEqual(editor_view('modules', 'edit'), { visible: true, mode: 'edit' })
  assert.deepEqual(editor_view('assets', 'edit'), { visible: false, mode: 'monitor' })
})
