import assert from 'node:assert/strict'
import test from 'node:test'
import { check_messages, local_path_hint, local_paths, path_hint, start_choice, workflow_hint } from '../src/lib/local_hints.ts'

const detected = { worker_id: 'here', worker_name: 'Hier-PC' }
const make_worker = (overrides = {}) => ({
  id: 'worker-1', name: 'Render-PC', online: true, status: 'ready', approved: true, available: true,
  ...overrides,
})
const make_ref = (overrides = {}) => ({ location: 'local', worker_id: 'worker-1', path: 'D:\\media', ...overrides })
const opts = { can_edit: false, is_admin: false }

test('local_paths converts string and object paths in module order and filters non-path and network settings', () => {
  const modules = [
    { id: 'm1', type_id: 'watch', settings: { folder: 'D:\\one', ignored: 'value' } },
    { id: 'm2', type_id: 'watch', settings: { folder: { path: 'E:\\two', worker_id: 'w2' } } },
    { id: 'm3', type_id: 'unknown', settings: { folder: 'F:\\three' } },
    { id: 'm4', type_id: 'watch', settings: { folder: '\\\\server\\share' } },
  ]
  const module_types = [{ id: 'watch', settings: [{ key: 'folder', type: 'path' }, { key: 'ignored', type: 'text' }] }]
  assert.deepEqual(local_paths(modules, module_types), [
    { module_id: 'm1', key: 'folder', ref: { location: 'local', worker_id: null, path: 'D:\\one' } },
    { module_id: 'm2', key: 'folder', ref: { location: 'local', worker_id: 'w2', path: 'E:\\two' } },
  ])
})

test('path_hint ignores network paths', () => {
  assert.equal(path_hint(make_ref({ location: 'network' }), null, [], opts), null)
})

test('path_hint requests the client when detection completed without a usable local worker', () => {
  const expected = {
    kind: 'no_client',
    text: 'Für „Dieser Rechner“ brauchst Du den Marathon-Client. Ist er installiert, starte ihn (Tray-Icon).',
    action: { kind: 'link', label: 'Worker-Client herunterladen', href: '/api/v1/client/download' },
  }
  assert.deepEqual(path_hint(make_ref({ worker_id: null }), null, [], opts), expected)
  assert.deepEqual(path_hint(make_ref({ worker_id: 'missing' }), null, [], opts), expected)
  assert.equal(path_hint(make_ref(), undefined, [make_worker()], opts), null)
})

test('path_hint waits for detection before reporting an unbound path', () => {
  const unbound_ref = make_ref({ worker_id: null })
  assert.equal(path_hint(unbound_ref, undefined, [], opts), null)
  assert.equal(path_hint(unbound_ref, null, [], opts)?.kind, 'no_client')
})

test('path_hint reports a different selected machine with the permitted bind action', () => {
  const worker = make_worker()
  assert.deepEqual(path_hint(make_ref(), detected, [worker], { ...opts, can_edit: true }), {
    kind: 'other_machine',
    text: 'Dieser Workflow arbeitet auf Render-PC.',
    action: { kind: 'bind', label: 'Auf diesen Rechner (Hier-PC) umstellen', worker_id: 'here' },
  })
  assert.deepEqual(path_hint(make_ref(), detected, [worker], opts), {
    kind: 'other_machine', text: 'Dieser Workflow arbeitet auf Render-PC.', action: null,
  })
  assert.deepEqual(path_hint(make_ref({ worker_id: null }), detected, [], opts), {
    kind: 'other_machine', text: 'Für diesen Pfad ist kein Rechner gewählt.', action: null,
  })
  assert.deepEqual(path_hint(make_ref({ worker_id: 'missing' }), detected, [], opts), {
    kind: 'other_machine', text: 'Worker oder Pfad existiert nicht mehr', action: null,
  })
})

test('path_hint reports a missing worker after machine matching', () => {
  assert.deepEqual(path_hint(make_ref({ worker_id: 'here' }), detected, [], opts), {
    kind: 'worker_state', text: 'Worker oder Pfad existiert nicht mehr', action: null,
  })
})

test('path_hint reports worker states in priority order and links to the appropriate control page', () => {
  const same_machine = { worker_id: 'worker-1', worker_name: 'Render-PC' }
  const cases = [
    [{ online: false, approved: false, status: 'stopped', available: false }, 'Render-PC ist offline'],
    [{ approved: false, status: 'stopped', available: false }, 'Render-PC wartet auf Freigabe durch einen Administrator'],
    [{ status: 'stopped', available: false }, 'Render-PC ist gestoppt'],
    [{ status: 'draining', available: false }, 'Render-PC nimmt keine neuen Jobs an'],
    [{ status: 'stopping', available: false }, 'Render-PC wird gestoppt'],
    [{ available: false }, 'Render-PC ist nicht verfügbar'],
  ]
  for (const [state, text] of cases) {
    assert.deepEqual(path_hint(make_ref(), same_machine, [make_worker(state)], opts), {
      kind: 'worker_state', text, action: { kind: 'link', label: 'Worker-Steuerung öffnen', href: '/worker-control' },
    })
  }
  assert.deepEqual(path_hint(make_ref(), null, [make_worker({ online: false })], { ...opts, is_admin: true }), {
    kind: 'worker_state', text: 'Render-PC ist offline',
    action: { kind: 'link', label: 'Worker-Einstellungen öffnen', href: '/workers/worker-1' },
  })
  assert.deepEqual(path_hint(make_ref(), null, [make_worker({ online: false })], opts), {
    kind: 'worker_state', text: 'Render-PC ist offline', action: null,
  })
  assert.equal(path_hint(make_ref(), same_machine, [make_worker()], opts), null)
})

test('workflow_hint uses the first local path and returns null without local paths', () => {
  const paths = [
    { module_id: 'network', key: 'path', ref: make_ref({ location: 'network' }) },
    { module_id: 'first', key: 'path', ref: make_ref({ worker_id: null }) },
    { module_id: 'second', key: 'path', ref: make_ref() },
  ]
  assert.deepEqual(workflow_hint(paths, null, [], opts), path_hint(paths[1].ref, null, [], opts))
  assert.equal(workflow_hint([paths[0]], detected, [], opts), null)
})

test('start_choice asks only when the detected machine differs from the first local path', () => {
  const path = { module_id: 'm1', key: 'folder', ref: make_ref() }
  const worker = make_worker()
  assert.deepEqual(start_choice([], detected, [worker]), { kind: 'direct' })
  assert.deepEqual(start_choice([path], undefined, [worker]), { kind: 'direct' })
  assert.deepEqual(start_choice([path], null, [worker]), { kind: 'direct' })
  assert.deepEqual(start_choice([{ ...path, ref: { ...path.ref, worker_id: 'here' } }], detected, [worker]), { kind: 'direct' })
  assert.deepEqual(start_choice([path], detected, [worker]), {
    kind: 'ask',
    here: { worker_id: 'here', label: 'Auf diesem Rechner (Hier-PC) starten' },
    bound: { worker_id: 'worker-1', label: 'Auf Render-PC starten' },
  })
  assert.deepEqual(start_choice([path], detected, []), {
    kind: 'ask', here: { worker_id: 'here', label: 'Auf diesem Rechner (Hier-PC) starten' }, bound: null,
  })
})

test('check_messages keeps the first non-ok message for each module', () => {
  assert.deepEqual(check_messages([
    { module_id: 'm1', status: 'ok', message: null },
    { module_id: 'm1', status: 'missing', message: 'Ordner fehlt' },
    { module_id: 'm1', status: 'error', message: 'Späterer Fehler' },
    { module_id: 'm2', status: 'error', message: 'Nicht erreichbar' },
    { module_id: 'm3', status: 'ok', message: 'ignoriert' },
  ]), { m1: 'Ordner fehlt', m2: 'Nicht erreichbar' })
})


test('a row folder on another machine has the server key and the numbered field label in its hint', () => {
  const modules = [{ id: 'm1', type_id: 'transcode', settings: { renditions: [
    { name: 'Proxy', target: make_ref() },
    { name: 'Master', target: '\\\\server\\share' },
    null,
    { name: 'Web', target: 'E:\\web' },
    { name: 'Mezzanine' },
  ] } }]
  const module_types = [{ id: 'transcode', settings: [{ key: 'renditions', label: 'Ausgänge', type: 'rows', columns: [
    { key: 'name', label: 'Name', type: 'text' }, { key: 'target', label: 'Ordner', type: 'path' },
  ] }] }]
  const paths = local_paths(modules, module_types)
  assert.deepEqual(paths.map(({ key, label }) => [key, label]), [
    ['renditions[0].target', 'Ausgänge 1: Ordner'], ['renditions[3].target', 'Ausgänge 4: Ordner'],
  ])
  assert.equal(local_path_hint(paths[0], detected, [make_worker()], opts)?.text,
    'Ausgänge 1: Ordner: Dieser Workflow arbeitet auf Render-PC.')
})
