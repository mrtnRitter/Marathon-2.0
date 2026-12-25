import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { transformSync } from 'rolldown/utils'
import { module_palette_drag_data, new_module_settings, parse_module_palette_drag_data } from '../src/lib/presets.ts'
import { create_node, new_module } from '../src/features/workflow-editor/graph_mapping.ts'
import { discard_module, module_discard_changed, update_inserted_baseline } from '../src/features/workflow-editor/module_discard.ts'

const helpers = await import('../src/lib/current_profile_refs.ts').catch(error => {
  if (error.code !== 'ERR_MODULE_NOT_FOUND' || !error.url?.endsWith('/current_profile_refs.ts')) throw error
  return {}
})
const module_type = { id: 'transcode', settings: ['free_rows', 'locked_rows', 'hidden_blocks'].map(key => ({
  key, type: 'rows', ...(key === 'hidden_blocks' ? { layout: 'blocks' } : {}), columns: [{ key: 'profile', type: 'profile' }],
})) }
const ref = (id = 'proxy', revision = 1) => ({ id, revision })
const info = (current_revision, deleted = false) => ({ current_revision, deleted })
const make_settings = () => ({ _preset: ref('preset', 4), free_rows: [
  { name: 'A', profile: ref() }, { name: 'B', profile: ref() }, { name: 'C', profile: ref('deleted') },
], locked_rows: [{ profile: ref() }], hidden_blocks: [{ id: 'block', profile: ref() }] })
const settle = () => new Promise(resolve => setImmediate(resolve))

function pending_request() {
  const calls = []
  const fetch_refs = (ids, signal) => new Promise((resolve, reject) => { calls.push({ ids, signal, resolve, reject }) })
  assert.equal(typeof helpers.create_palette_profile_updates, 'function')
  return { calls, updates: helpers.create_palette_profile_updates(fetch_refs) }
}

function insert(updates, id) {
  const node = { settings: make_settings() }
  updates.start(id, module_type, node.settings, () => { node.settings = updates.apply(id, node.settings) })
  return node
}

function palette_canvas(updates, existing) {
  const source = readFileSync(new URL('../src/features/workflow-editor/WorkflowCanvas.tsx', import.meta.url), 'utf8')
  const declaration = source.match(/  const add_module = [\s\S]+?(?=\n  const on_drop)/)?.[0]
  assert.ok(declaration)
  let nodes = [existing]
  const inserted_baselines = { current: new Map() }
  const env = {
    module_types: [module_type], new_module_settings, create_node, new_module, palette_profiles: updates, inserted_baselines, update_inserted_baseline, discard_module, module_discard_changed,
    get nodes() { return nodes },
    palette_index: { current: 0 }, set_nodes: update => { nodes = update(nodes) }, set_dirty: () => {},
  }
  const code = `const { module_types, new_module_settings, create_node, new_module, palette_profiles, inserted_baselines, update_inserted_baseline, module_discard_changed, discard_module, nodes, palette_index, set_nodes, set_dirty } = env; ${declaration}`
  const add_module = new Function('env', `${transformSync('palette.ts', code).code}\nreturn add_module`)(env)
  return {
    add: (lists = { locked_keys: ['locked_rows'], hidden_keys: ['hidden_blocks'] }) => {
      const entry = { module_type, label: 'Preset', preset: {
        module_type_id: 'transcode', id: 'preset', revision: 4, description: '', settings: make_settings(), ...lists,
      } }
      const data = parse_module_palette_drag_data(module_palette_drag_data(entry))
      assert.ok(data)
      add_module(data, { x: 1, y: 2 })
    },
    nodes: () => nodes,
    baselines: () => inserted_baselines.current,
    replace_module: (id, module) => { nodes = nodes.map(node => node.id === id ? { ...node, data: { ...node.data, module } } : node) },
  }
}

test('palette inserts immediately and only advances unchanged references of new modules, outside locked and hidden settings', async () => {
  const { calls, updates } = pending_request()
  const existing = { id: 'existing', data: { module: { settings: make_settings() } } }
  const canvas = palette_canvas(updates, existing)
  canvas.add()
  canvas.add()
  const [, first_node] = canvas.nodes()
  const inserted = first_node.data.module
  assert.equal(canvas.nodes().length, 3)
  assert.equal(inserted.settings.free_rows[0].profile.revision, 1)
  assert.equal(module_discard_changed(inserted, canvas.baselines().get(inserted.id)), false)
  assert.deepEqual(inserted.settings._preset, ref('preset', 4))
  const [first, changed, deleted] = inserted.settings.free_rows
  canvas.replace_module(inserted.id, { ...inserted, settings: { ...inserted.settings, free_rows: [
    { ...changed, profile: ref('proxy', 6) }, { ...first, name: 'Renamed' }, deleted,
  ] } })
  const discarded_node = canvas.nodes()[2]
  const discarded_baseline = canvas.baselines().get(discarded_node.id)
  const edited_before_discard = { ...discarded_node.data.module, name: 'Draft', settings: { ...discarded_node.data.module.settings, quality: 9 } }
  canvas.replace_module(discarded_node.id, discard_module(edited_before_discard, discarded_baseline))
  await settle()
  assert.deepEqual(calls.map(call => call.ids), [['proxy', 'deleted']])
  calls[0].resolve({ proxy: info(5), deleted: info(8, true) })
  await settle()
  const [untouched, updated, second] = canvas.nodes()
  assert.deepEqual(updated.data.module.settings.free_rows, [
    { name: 'B', profile: ref('proxy', 6) }, { name: 'Renamed', profile: ref('proxy', 5) }, deleted,
  ])
  assert.equal(second.data.module.settings.free_rows[0].profile.revision, 5)
  assert.equal(canvas.baselines().get(updated.id).settings.free_rows[0].profile.revision, 5)
  assert.equal(canvas.baselines().get(second.id).settings.free_rows[0].profile.revision, 5)
  assert.equal(module_discard_changed(second.data.module, canvas.baselines().get(second.id)), false)
  for (const node of [updated, second]) {
    assert.deepEqual(node.data.module.settings.locked_rows, make_settings().locked_rows)
    assert.deepEqual(node.data.module.settings.hidden_blocks, make_settings().hidden_blocks)
  }
  assert.equal(untouched, existing)
  assert.equal(untouched.data.module.settings.free_rows[0].profile.revision, 1)
})

test('palette preserves every profile reference if either preset rule list is missing', async () => {
  const { calls, updates } = pending_request()
  const existing = { id: 'existing' }
  const canvas = palette_canvas(updates, existing)
  for (const lists of [{ locked_keys: [] }, { hidden_keys: [] }, {}]) canvas.add(lists)
  await settle()
  for (const call of calls) call.resolve({ proxy: info(5) })
  await settle()
  assert.deepEqual(canvas.nodes().slice(1).map(node => node.data.module.settings), Array.from({ length: 3 }, make_settings))
  assert.equal(calls.length, 0)
})

test('palette ignores replies after save, removal or reset but retains them after a failed save', async () => {
  const { calls, updates } = pending_request()
  const saved = insert(updates, 'saved')
  const failed = insert(updates, 'failed')
  const removed = insert(updates, 'removed')
  updates.begin_save(['saved', 'failed'])
  updates.cancel('removed')
  await settle()
  calls[0].resolve({ proxy: info(9) })
  await settle()
  assert.equal(saved.settings.locked_rows[0].profile.revision, 1)
  assert.equal(failed.settings.locked_rows[0].profile.revision, 1)
  assert.equal(updates.apply('failed', failed.settings).locked_rows[0].profile.revision, 9)
  updates.finish_save(['saved'], true)
  updates.finish_save(['failed'], false)
  assert.equal(saved.settings.locked_rows[0].profile.revision, 1)
  assert.equal(failed.settings.locked_rows[0].profile.revision, 9)
  assert.equal(removed.settings.locked_rows[0].profile.revision, 1)
  const reset = insert(updates, 'reset')
  await settle()
  updates.cancel()
  assert.equal(calls[1].signal.aborted, true)
  calls[1].resolve({ proxy: info(10) })
  await settle()
  assert.equal(reset.settings.locked_rows[0].profile.revision, 1)
})

test('palette times out at 15 seconds and ignores errors and late answers without overwriting the preset reference', async ({ mock }) => {
  mock.timers.enable({ apis: ['setTimeout'] })
  const { calls, updates } = pending_request()
  const timed_out = insert(updates, 'timeout')
  await settle()
  mock.timers.tick(14_999)
  assert.equal(calls[0].signal.aborted, false)
  mock.timers.tick(1)
  assert.equal(calls[0].signal.aborted, true)
  await settle()
  const rejected = insert(updates, 'rejected')
  await settle()
  calls[0].resolve({ proxy: info(7) })
  calls[1].reject(new Error('offline'))
  await settle()
  assert.deepEqual(timed_out.settings, make_settings())
  assert.deepEqual(rejected.settings, make_settings())
})
