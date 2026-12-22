import assert from 'node:assert/strict'
import test from 'node:test'
import * as setting_rules from '../src/lib/preset_setting_rules.ts'
import {
  normalize_preset_setting_lists,
  preset_form_setting_errors,
  preset_setting_flags,
  preset_setting_value,
  required_setting_empty,
  update_preset_setting,
} from '../src/lib/preset_setting_rules.ts'

test('hiding a setting closes its lock', () => {
  assert.deepEqual(update_preset_setting(['first'], [], [], 'first', 'eye', true), {
    locked_keys: ['first'],
    hidden_keys: ['first'],
  })
})

test('a hidden setting cannot be unlocked', () => {
  assert.deepEqual(update_preset_setting(['first'], ['first'], ['first'], 'first', 'lock', false), {
    locked_keys: ['first'],
    hidden_keys: ['first'],
  })
})

test('standard presets allow lock and eye controls', () => {
  assert.deepEqual(preset_setting_flags('first', ['first'], ['first']), {
    show_controls: true,
    locked: true,
    hidden: true,
    lock_disabled: true,
    eye_disabled: false,
  })
  assert.deepEqual(normalize_preset_setting_lists(['first'], ['first'], ['first']), {
    locked_keys: ['first'],
    hidden_keys: ['first'],
  })
})

test('locked and hidden lists follow module setting order', () => {
  assert.deepEqual(normalize_preset_setting_lists(
    ['first', 'second', 'third'], ['third', 'first'], ['second'],
  ), { locked_keys: ['first', 'second', 'third'], hidden_keys: ['second'] })
})


test('preset selection comes first in both rule lists', () => {
  assert.deepEqual(normalize_preset_setting_lists(['first', 'second'], ['second', '_preset'], ['first', '_preset']), {
    locked_keys: ['_preset', 'first', 'second'],
    hidden_keys: ['_preset', 'first'],
  })
  assert.deepEqual(update_preset_setting(['first'], ['first'], [], '_preset', 'lock', true), {
    locked_keys: ['_preset', 'first'],
    hidden_keys: [],
  })
})

test('preset selection can be hidden without a value', () => {
  const { preset_panel_policy, preset_panel_setting_flags } = setting_rules
  const admin = preset_panel_policy(null, null, true)
  const visible = preset_panel_setting_flags('_preset', [], [], false, admin)
  assert.equal(visible.eye_disabled, false)
  const hidden = update_preset_setting(['first'], [], [], '_preset', 'eye', true)
  assert.deepEqual(hidden, { locked_keys: ['_preset'], hidden_keys: ['_preset'] })
  const flags = preset_panel_setting_flags('_preset', hidden.locked_keys, hidden.hidden_keys, false, admin)
  assert.equal(flags.hidden, true)
  assert.equal(flags.lock_disabled, true)
  assert.deepEqual(update_preset_setting(['first'], hidden.locked_keys, hidden.hidden_keys, '_preset', 'lock', false), hidden)
  assert.deepEqual(update_preset_setting(['first'], hidden.locked_keys, hidden.hidden_keys, '_preset', 'eye', false), {
    locked_keys: ['_preset'], hidden_keys: [],
  })
  const inherited = preset_panel_policy({ can_edit: true, base_hidden_keys: ['_preset'] }, null, false)
  assert.equal(preset_panel_setting_flags('_preset', [], [], false, inherited).visible, false)
})

const required_text = { key: 'name', label: 'Name', type: 'text', required: true }
const required_rows = { key: 'outputs', label: 'Ausgänge', type: 'rows', required: true, columns: [required_text] }

test('only blank required text counts as empty', () => {
  assert.equal(required_setting_empty(required_text, ' \t\n'), true)
  assert.equal(required_setting_empty(required_text, ' Wert '), false)
  assert.equal(required_setting_empty({ ...required_text, required: false }, ''), false)
})

test('null is empty but a boolean, number or object is not a blank value', () => {
  assert.equal(required_setting_empty(required_text, null), true)
  for (const value of [false, 0, {}, { path: '' }]) {
    assert.equal(required_setting_empty(required_text, value), false)
  }
})

test('empty lists count as empty only when the setting itself is required', () => {
  assert.equal(required_setting_empty(required_rows, []), true)
  assert.equal(required_setting_empty({ ...required_rows, required: false }, []), false)
})

test('any blank required column makes a row setting incomplete', () => {
  const rows_spec = { ...required_rows, required: false }
  for (const blank of [' ', null, []]) {
    assert.equal(required_setting_empty(rows_spec, [{ name: 'HD' }, { name: blank }]), true)
  }
  assert.equal(required_setting_empty(rows_spec, [{}]), true)
})

test('filled required cells allow empty optional cells', () => {
  const rows_spec = { ...required_rows, columns: [...required_rows.columns, { key: 'note', type: 'text' }] }
  assert.equal(required_setting_empty(rows_spec, [{ name: 'HD', note: '' }, { name: 'UHD' }]), false)
})

test('blank required settings disable both controls without resetting lock or eye state', () => {
  for (const [locked, hidden] of [[false, false], [true, false], [true, true]]) {
    const flags = (value) => preset_setting_flags('name', locked ? ['name'] : [], hidden ? ['name'] : [],
      required_setting_empty(required_text, value))
    assert.deepEqual(flags(''), { show_controls: true, locked, hidden, lock_disabled: true, eye_disabled: true })
    assert.deepEqual(flags('HD'), { show_controls: true, locked, hidden, lock_disabled: hidden, eye_disabled: false })
  }
})

test('preset validation ignores blank required settings and cells but retains other errors', () => {
  const amount = { key: 'amount', label: 'Zahl', type: 'number', required: true }
  const mode = { key: 'mode', label: 'Modus', type: 'select', options: ['A'], required: true }
  const module_type = { settings: [amount, { ...required_rows, columns: [required_text, mode] }] }
  assert.deepEqual(preset_form_setting_errors(module_type, { amount: '', outputs: null }), {})
  assert.deepEqual(preset_form_setting_errors(module_type, { amount: '', outputs: [{ name: '', mode: '' }] }), {})
  assert.deepEqual(preset_form_setting_errors(module_type, { amount: 'falsch', outputs: [{ name: '', mode: 'A' }, { name: '', mode: 'B' }] }), {
    amount: 'Zahl erwartet', outputs: 'Eintrag 2: Modus ungültig',
  })
})

test('cleared required path controls store a server-recognized blank value', () => {
  const target = { key: 'target', label: 'Ordner', type: 'path', required: true }
  const optional_path = { ...target, key: 'optional', required: false }
  const rows_spec = { ...required_rows, columns: [...required_rows.columns, target, optional_path] }
  const blank = { path: '  ', location: 'local', worker_id: null }
  const filled = { ...blank, path: '/media' }
  assert.equal(preset_setting_value(target, blank), '')
  assert.equal(preset_setting_value(target, filled), filled)
  const source = [{ name: 'HD', target: blank, optional: blank }, { name: 'UHD', target: filled }]
  const updated = preset_setting_value(rows_spec, source)
  assert.deepEqual(updated, [{ ...source[0], target: '' }, source[1]])
  assert.equal(source[0].target, blank)
  assert.equal(required_setting_empty(rows_spec, updated), true)
})


test('required path objects match the server rule in settings and row cells', () => {
  const path = { key: 'target', type: 'path', required: true }
  const rows = { key: 'outputs', type: 'rows', required: true, columns: [path] }
  for (const value of [{ path: '' }, { path: '  ' }, {}, { path: null }]) {
    assert.equal(required_setting_empty(path, value), true)
    assert.equal(required_setting_empty(rows, [{ target: value }]), true)
  }
  for (const value of [{ path: '/output' }, { path: 12 }, { path: false }]) {
    assert.equal(required_setting_empty(path, value), false)
    assert.equal(required_setting_empty(rows, [{ target: value }]), false)
  }
})


test('required text uses the same Unicode whitespace as the server', () => {
  for (const value of ['\u001c', '\u0085', ' \t']) assert.equal(required_setting_empty(required_text, value), true)
  assert.equal(required_setting_empty(required_text, '\ufeff'), false)
})


test('preset panel protects all base rules on creation and only inherited rules when editing', () => {
  const settings = {
    can_edit: true, locked_keys: ['locked', 'hidden', 'own', 'own_hidden', '_preset'], hidden_keys: ['hidden', 'own_hidden'],
    base_locked_keys: ['locked', 'hidden'], base_hidden_keys: ['hidden'],
  }
  const policy = setting_rules.preset_panel_policy
  const flags = (key, options) => setting_rules.preset_panel_setting_flags(key, settings.locked_keys, settings.hidden_keys, false, options)
  const creating = policy(null, settings, false)
  assert.equal(flags('own', creating).value_disabled, true)
  assert.equal(flags('own', creating).lock_disabled, true)
  assert.equal(flags('_preset', creating).lock_disabled, true)
  assert.equal(flags('own_hidden', creating).eye_disabled, true)
  assert.equal(flags('own_hidden', creating).visible, false)
  assert.equal(flags('new', creating).eye_disabled, false)

  const editing = policy(settings, null, false)
  assert.equal(flags('locked', editing).locked, true)
  assert.equal(flags('locked', editing).lock_disabled, true)
  assert.equal(flags('locked', editing).eye_disabled, false)
  assert.equal(flags('hidden', editing).hidden, true)
  assert.equal(flags('hidden', editing).eye_disabled, true)
  assert.equal(flags('hidden', editing).visible, false)
  assert.equal(flags('own', editing).value_disabled, false)
  assert.equal(flags('own', editing).lock_disabled, false)
  assert.equal(flags('own_hidden', editing).visible, true)
  assert.equal(flags('own_hidden', editing).eye_disabled, false)

  const admin = policy(settings, null, true)
  assert.equal(flags('locked', admin).lock_disabled, false)
  assert.equal(flags('hidden', admin).visible, true)
  assert.equal(flags('hidden', admin).eye_disabled, false)
})

test('read-only preset settings omit hidden values and do not show rule controls', () => {
  const preset = { can_edit: false, locked_keys: ['hidden'], hidden_keys: ['hidden'], base_locked_keys: [], base_hidden_keys: [] }
  const policy = setting_rules.preset_panel_policy(preset, null, false)
  const flags = key => setting_rules.preset_panel_setting_flags(key, preset.locked_keys, preset.hidden_keys, false, policy)
  assert.equal(policy.can_edit, false)
  assert.equal(flags('hidden').visible, false)
  assert.equal(flags('visible').visible, true)
  assert.equal(flags('visible').show_controls, false)
  assert.equal(flags('visible').value_disabled, true)
})

test('only the eye is red when a locked setting is hidden', () => {
  assert.deepEqual(setting_rules.preset_rule_icon_variants({ locked: true, hidden: true }), { lock: 'normal', eye: 'danger' })
})

test('only the lock is red when a locked setting is visible', () => {
  assert.deepEqual(setting_rules.preset_rule_icon_variants({ locked: true, hidden: false }), { lock: 'danger', eye: 'normal' })
})

test('neither icon is red when the setting is free and visible', () => {
  assert.deepEqual(setting_rules.preset_rule_icon_variants({ locked: false, hidden: false }), { lock: 'normal', eye: 'normal' })
})
