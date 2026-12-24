import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { create_module_notice_store, notice_hints } from '../src/lib/module_notices.ts'

const read = path => readFileSync(new URL(`../src/${path}`, import.meta.url), 'utf8')

const make_module = (id, name, revision) => ({
  id, type_id: 'transcode', name, settings: { _preset: { id: `preset-${id}`, revision } },
})
const module_type = { id: 'transcode', settings: [] }
const changed_notice = (id, name, current_revision) => ({
  kind: 'preset', id: `preset-${id}`, name, current_revision, deleted: false,
})

const flush = () => new Promise(resolve => setTimeout(resolve, 10))

test('module notice store drives the module warning and adopting the revision clears it', async () => {
  const module = make_module('one', 'Erstes', 1)
  const store = create_module_notice_store(async modules => Object.fromEntries(
    modules.map(request => [request.id, [changed_notice('one', 'Transcode', 2)]]),
  ), { delay_ms: 0 })
  try {
    assert.equal(store.get(module, module_type), null)
    await flush()
    const hints = notice_hints(module, module_type, store.get(module, module_type))
    assert.deepEqual(hints.map(hint => hint.text), ['Preset „Transcode“ wurde geändert.'])
    module.settings._preset.revision = 2
    assert.deepEqual(notice_hints(module, module_type, store.get(module, module_type)), [])
    module.settings._preset.revision = 1
    assert.deepEqual(notice_hints(module, module_type, store.get(module, module_type)).map(hint => hint.text), ['Preset „Transcode“ wurde geändert.'])

    const source = read('features/workflow-editor/ModuleNode.tsx')
    assert.ok(/export function use_module_notices\(/.test(source), 'ModuleNode exports the store-backed notices hook')
    assert.ok(/notice_hints\(module, module_type, use_module_notices\(module, module_type\)\)/.test(source), 'ModuleNode derives warning text from store notices')
    assert.ok(!/module_revision_hints/.test(source), 'ModuleNode no longer derives notice state locally')
  } finally {
    store.dispose()
  }
})

test('profile notice hides on adoption and returns immediately after reverting', async () => {
  const profile_type = {
    id: 'transcode',
    settings: [{ key: 'profiles', columns: [{ key: 'profile', type: 'profile' }] }],
  }
  const module = {
    id: 'profile-module', type_id: 'transcode', name: 'Profilmodul',
    settings: { profiles: [{ profile: { id: 'profile-one', revision: 1 } }] },
  }
  const store = create_module_notice_store(async modules => Object.fromEntries(
    modules.map(request => [request.id, [{ kind: 'profile', id: 'profile-one', name: 'Farbe', current_revision: 2, deleted: false }]]),
  ), { delay_ms: 0 })
  try {
    assert.equal(store.get(module, profile_type), null)
    await flush()
    assert.deepEqual(notice_hints(module, profile_type, store.get(module, profile_type)).map(hint => hint.text), ['Profil „Farbe“ wurde geändert.'])
    module.settings.profiles[0].profile.revision = 2
    assert.deepEqual(notice_hints(module, profile_type, store.get(module, profile_type)), [])
    module.settings.profiles[0].profile.revision = 1
    assert.deepEqual(notice_hints(module, profile_type, store.get(module, profile_type)).map(hint => hint.text), ['Profil „Farbe“ wurde geändert.'])
  } finally {
    store.dispose()
  }
})

test('workflow action chip lists modules with adoptable preset notices in node order', () => {
  const modules = [
    make_module('first', 'Erstes', 1),
    make_module('same', 'Gleich', 2),
    make_module('last', 'Letztes', 1),
  ]
  const notices = new Map([
    ['first', [changed_notice('first', 'A', 3)]],
    ['same', [changed_notice('same', 'B', 2)]],
    ['last', [changed_notice('last', 'C', 4)]],
  ])
  const names = modules.flatMap(module => notice_hints(module, module_type, notices.get(module.id))
    .some(hint => hint.kind === 'preset' && hint.accept_revision !== undefined) ? [module.name] : [])
  assert.deepEqual(names, ['Erstes', 'Letztes'])

  const source = read('features/workflow-editor/WorkflowCanvas.tsx')
  assert.ok(/notice_hints/.test(source), 'the action chip reads server notices')
  assert.ok(/useSyncExternalStore/.test(source), 'store changes rerender the action chip')
  assert.ok(/useMemo\(\(\) => nodes\.flatMap\([\s\S]*?notice_store\?\.get\(module, module_type\)[\s\S]*?\), \[nodes, notice_store, notice_version\]\)/.test(source), 'the chip memo reads notices with node, store, and version dependencies')
  assert.ok(/Preset geändert: \$\{[^}]*\.join\(', '\)\}/.test(source), 'the existing chip text remains unchanged')
  assert.ok(!/changed_preset_module_names/.test(source), 'the old preset-only helper is not used')
})

test('workflow detail creates and disposes one notice store per workflow and invalidates it on live changes', () => {
  const source = read('pages/WorkflowDetailPage.tsx')
  assert.ok(/create_module_notice_store/.test(source), 'workflow detail owns a notice store')
  assert.ok(/post_workflow_notices\(workflow_id, modules, \{ quiet: true, signal \}\)/.test(source), 'notice lookups are quiet and abortable')
  assert.ok(/useEffect\(\(\) => \{\s*const store = create_module_notice_store/.test(source), 'each effect setup creates a fresh store for StrictMode replay')
  assert.ok(/set_notice_store_entry\(\{ workflow_id, store \}\)/.test(source), 'the active workflow receives its effect-owned store')
  assert.ok(/notice_store_entry\?\.workflow_id === workflow_id/.test(source), 'a previous workflow store is not exposed during a switch')
  assert.ok(/subscribe_live\(\['presets', 'profiles', 'object_shares'\], \(\) => store\.invalidate\(\)\)/.test(source), 'live changes invalidate cached results')
  assert.ok(/unsubscribe\(\)/.test(source), 'the live subscription is removed on cleanup')
  assert.ok(/store\.dispose\(\)/.test(source), 'the effect-owned store is disposed on cleanup')
  assert.ok(!/useMemo\(\(\) => create_module_notice_store/.test(source), 'the disposed store is not reused after StrictMode effect replay')
  assert.ok(!/missing_preset_refs/.test(source), 'the old local missing-preset map is removed')
  const node_source = read('features/workflow-editor/ModuleNode.tsx')
  assert.ok(/notice_store: ModuleNoticeStore \| null/.test(node_source), 'LocalHintsContextValue exposes the notice store')
})
