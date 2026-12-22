import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import * as module_settings from '../src/lib/module_settings.ts'

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8')

test('module settings put blocks last without changing schema order or the input', () => {
  const first_block = Object.freeze({ key: 'first_block', layout: 'blocks' })
  const first = Object.freeze({ key: 'first' })
  const second_block = Object.freeze({ key: 'second_block', layout: 'blocks' })
  const second = Object.freeze({ key: 'second', layout: null })
  const schema = Object.freeze([first_block, first, second_block, second])

  const ordered = module_settings.ordered_module_settings(schema)
  assert.notStrictEqual(ordered, schema)
  assert.deepEqual(ordered, [first, second, first_block, second_block])
  assert.deepEqual(schema, [first_block, first, second_block, second])
})

test('every catalog module keeps each setting once and preserves schema order within both groups', () => {
  const layouts = JSON.parse(read('./fixtures/module_setting_layouts.json'))
  for (const [module_id, schema] of Object.entries(layouts)) {
    const ordered = module_settings.ordered_module_settings(schema)
    const keys = ordered.map(setting => setting.key)
    assert.deepEqual([...keys].sort(), schema.map(setting => setting.key).sort(), module_id)
    assert.equal(new Set(keys).size, keys.length, module_id)

    const schema_groups = [false, true].map(blocks => schema.filter(setting => (setting.layout === 'blocks') === blocks))
    assert.deepEqual(ordered, schema_groups.flat(), module_id)
  }
})

test('edit, monitor and preset settings render the shared display order', () => {
  const editor = read('../src/features/workflow-editor/ModuleSettingsPanel.tsx')
  const activity = read('../src/features/workflow-editor/ModuleActivityPanel.tsx')
  const preset = read('../src/features/presets/PresetPanel.tsx')

  assert.match(editor, /const settings = ordered_module_settings\(data\.module_type\.settings\)/)
  assert.doesNotMatch(editor, /module_type\.settings\s*\]?\s*\.(?:sort|toSorted)\s*\(/)
  assert.match(editor, /\bsettings\.map\(/)
  assert.match(activity, /<ModuleSettingsForm\s+data=\{data\}\s+read_only\s*\/>/)
  assert.match(preset, /const visible_settings = ordered_module_settings\(module_type\.settings\)\.filter\(/)
  assert.match(preset, /\{visible_settings\.map\(/)
})
