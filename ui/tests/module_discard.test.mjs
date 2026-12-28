import assert from 'node:assert/strict'
import test from 'node:test'
import { discard_module, module_baseline, module_discard_changed, set_module_checkpoint, update_inserted_baseline } from '../src/features/workflow-editor/module_discard.ts'
import { notice_hints } from '../src/lib/module_notices.ts'

const make_module = overrides => ({
  id: 'module-1', type_id: 'transcode', name: 'Current', description: 'Current description',
  settings: { quality: 9, _layout: { x: 4, y: 5 } }, position: { x: 10, y: 20 }, size: { width: 300, height: 200 },
  locked: true, preset: { id: 'current', revision: 2 }, extra: 'preserved', ...overrides,
})

test('module_baseline prefers a saved module, falls back to inserted, then returns null', () => {
  const saved = make_module({ id: 'module-1', name: 'Saved' })
  const inserted = make_module({ id: 'inserted-1', name: 'Inserted' })
  const inserted_map = new Map([['module-1', inserted], ['inserted-1', inserted]])
  assert.equal(module_baseline([saved], inserted_map, 'module-1'), saved)
  assert.equal(module_baseline([], inserted_map, 'inserted-1'), inserted)
  assert.equal(module_baseline([], inserted_map, 'missing'), null)
  inserted_map.clear()
  assert.equal(module_baseline([], inserted_map, 'inserted-1'), null, 'reset removes the inserted baseline')
})

test('module_discard_changed detects settings, name and description, but ignores layout', () => {
  const baseline = make_module({ settings: { quality: 5, _layout: { x: 1 } }, name: 'Saved', description: 'Saved description' })
  assert.equal(module_discard_changed(make_module({ settings: { quality: 6, _layout: { x: 1 } }, name: 'Saved', description: 'Saved description' }), baseline), true)
  assert.equal(module_discard_changed(make_module({ settings: { quality: 5, _layout: { x: 1 } }, name: 'Current', description: 'Saved description' }), baseline), true)
  assert.equal(module_discard_changed(make_module({ settings: { quality: 5, _layout: { x: 1 } }, name: 'Saved', description: 'Current description' }), baseline), true)
  assert.equal(module_discard_changed(make_module({ settings: { quality: 5, _layout: { x: 9 } }, name: 'Saved', description: 'Saved description' }), baseline), false)
})

test('discard_module restores saved fields deeply and preserves current layout and other fields', () => {
  const baseline = make_module({
    settings: { quality: 5, nested: { value: 'saved' } }, name: 'Saved', description: 'Saved description',
    preset: { id: 'saved', revision: 1 }, position: { x: 1, y: 2 }, size: { width: 100, height: 120 }, locked: false,
  })
  const current = make_module({
    settings: { quality: 9, nested: { value: 'current' } }, position: { x: 50, y: 60 },
    size: { width: 400, height: 500 }, locked: true,
  })
  const discarded = discard_module(current, baseline)
  assert.deepEqual(discarded.settings, baseline.settings)
  assert.notEqual(discarded.settings, baseline.settings)
  assert.notEqual(discarded.settings.nested, baseline.settings.nested)
  assert.equal(discarded.name, baseline.name)
  assert.equal(discarded.description, baseline.description)
  assert.equal(discarded.preset, baseline.preset)
  assert.equal(discarded.position, current.position)
  assert.equal(discarded.size, current.size)
  assert.equal(discarded.locked, current.locked)
  assert.equal(discarded.extra, current.extra)
})


test('discard restores stale preset references so their notice returns immediately', () => {
  const baseline = make_module({ settings: { quality: 5, _preset: { id: 'preset-1', revision: 1 } } })
  const current = make_module({ settings: { quality: 5, _preset: { id: 'preset-1', revision: 2 } } })
  const module_type = { id: 'transcode', settings: [] }
  const notices = [{ kind: 'preset', id: 'preset-1', name: 'Transcode', current_revision: 2 }]

  assert.deepEqual(notice_hints(current, module_type, notices), [])
  const discarded = discard_module(current, baseline)
  assert.deepEqual(notice_hints(discarded, module_type, notices), [
    { kind: 'preset', id: 'preset-1', name: 'Transcode', text: 'Preset „Transcode“ wurde geändert.', accept_revision: 2 },
  ])
})


test('late profile revisions update an inserted baseline without creating a discard change', () => {
  const inserted = make_module({ id: 'inserted-profile', settings: { profile: { id: 'p', revision: 1 } } })
  const baselines = new Map([[inserted.id, inserted]])
  assert.equal(module_discard_changed(inserted, inserted), false)
  update_inserted_baseline(baselines, inserted.id, settings => ({
    ...settings,
    profile: { ...settings.profile, revision: 2 },
  }))
  const baseline = baselines.get(inserted.id)
  const current = { ...inserted, settings: { profile: { id: 'p', revision: 2 } } }
  assert.deepEqual(baseline.settings, current.settings)
  assert.equal(module_discard_changed(current, baseline), false)

  let applied = false
  update_inserted_baseline(new Map(), 'missing', settings => { applied = true; return settings })
  assert.equal(applied, false)
})


test('module_baseline prefers checkpoints but preserves the existing default', () => {
  const saved = make_module({ name: 'Saved' })
  const inserted = make_module({ name: 'Inserted' })
  const checkpoint = make_module({ name: 'Checkpoint' })
  const inserted_map = new Map([['module-1', inserted]])
  const checkpoints = new Map([['module-1', checkpoint]])

  assert.equal(module_baseline([saved], inserted_map, 'module-1'), saved)
  assert.equal(module_baseline([saved], inserted_map, 'module-1', checkpoints), checkpoint)
})

test('set_module_checkpoint stores a deep copy', () => {
  const module = make_module({ settings: { quality: 5, nested: { value: 'before' } } })
  const checkpoints = new Map()
  set_module_checkpoint(checkpoints, module)
  module.settings.nested.value = 'after'

  assert.notEqual(checkpoints.get(module.id), module)
  assert.notEqual(checkpoints.get(module.id).settings, module.settings)
  assert.equal(checkpoints.get(module.id).settings.nested.value, 'before')
})

test('module_discard_changed compares against the checkpoint module', () => {
  const checkpoint = make_module({ settings: { quality: 5 } })
  assert.equal(module_discard_changed(make_module({ settings: { quality: 5 } }), checkpoint), false)
  assert.equal(module_discard_changed(make_module({ settings: { quality: 6 } }), checkpoint), true)
})

test('clearing checkpoints restores the saved module baseline', () => {
  const saved = make_module({ name: 'Saved' })
  const checkpoint = make_module({ name: 'Checkpoint' })
  const checkpoints = new Map([['module-1', checkpoint]])
  assert.equal(module_baseline([saved], new Map(), 'module-1', checkpoints), checkpoint)
  checkpoints.clear()
  assert.equal(module_baseline([saved], new Map(), 'module-1', checkpoints), saved)
})
