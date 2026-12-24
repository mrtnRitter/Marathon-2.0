import assert from 'node:assert/strict'
import test from 'node:test'
import { blocked_message, issue_title, notice_text, split_startable } from '../src/lib/workflow_issues.ts'

test('split_startable separates inactive workflows with issues', () => {
  const workflows = [
    { name: 'A', active: false, issues: ['W'] },
    { name: 'B', active: false, issues: [] },
    { name: 'C', active: true, issues: ['X'] },
  ]
  const result = split_startable(workflows)
  assert.deepEqual(result.blocked, [workflows[0]])
  assert.deepEqual(result.startable, [workflows[1], workflows[2]])
})

test('blocked_message describes no, one, or multiple blocked workflows', () => {
  assert.equal(blocked_message([]), null)
  assert.equal(blocked_message([{ name: 'A' }]), '„A“ kann nicht gestartet werden: Einstellungen prüfen')
  assert.equal(blocked_message([{ name: 'A' }, { name: 'B' }]), '2 Workflows können nicht gestartet werden: Einstellungen prüfen')
})

test('issue_title lists modules that need settings checked', () => {
  assert.equal(issue_title(['W', 'X']), 'Einstellungen prüfen: W, X')
  assert.equal(issue_title(['x']), 'Einstellungen prüfen: x')
})

test('notice_text describes each preset and profile count combination', () => {
  const preset = { module: 'A', kind: 'preset', id: 'p1', name: 'Voreinstellung' }
  const profile = { module: 'B', kind: 'profile', id: 'r1', name: 'Profilname' }
  const second_preset = { module: 'C', kind: 'preset', id: 'p2', name: 'Andere Voreinstellung' }
  const second_profile = { module: 'D', kind: 'profile', id: 'r2', name: 'Anderes Profil' }

  assert.equal(notice_text([preset]), 'Preset „Voreinstellung“ hat sich geändert')
  assert.equal(notice_text([profile]), 'Profil „Profilname“ hat sich geändert')
  assert.equal(notice_text([preset, profile]), 'Preset „Voreinstellung“ und Profil „Profilname“ haben sich geändert')
  assert.equal(notice_text([preset, second_preset, profile]), 'Mehrere Presets und Profile haben sich geändert')
  assert.equal(notice_text([preset, second_preset]), 'Mehrere Presets haben sich geändert')
  assert.equal(notice_text([profile, second_profile]), 'Mehrere Profile haben sich geändert')
  assert.equal(notice_text([]), null)
})

test('notice_text counts a preset shared by multiple modules once', () => {
  const notices = [
    { module: 'A', kind: 'preset', id: 'p1', name: 'Voreinstellung' },
    { module: 'B', kind: 'preset', id: 'p1', name: 'Voreinstellung' },
  ]
  assert.equal(notice_text(notices), 'Preset „Voreinstellung“ hat sich geändert')
})

test('issue_title combines only present settings and notice lines', () => {
  const notices = [{ module: 'A', kind: 'profile', id: 'r1', name: 'Profilname' }]
  assert.equal(issue_title(['X'], notices), 'Einstellungen prüfen: X\nProfil „Profilname“ hat sich geändert')
  assert.equal(issue_title([], notices), 'Profil „Profilname“ hat sich geändert')
  assert.equal(issue_title(['X']), 'Einstellungen prüfen: X')
  assert.equal(issue_title([]), '')
})

test('split_startable ignores preset and profile notices', () => {
  const workflows = [{ name: 'A', active: false, issues: [], notices: [{ module: 'M', kind: 'preset', id: 'p1', name: 'Preset' }] }]
  const result = split_startable(workflows)
  assert.deepEqual(result.blocked, [])
  assert.deepEqual(result.startable, workflows)
})
