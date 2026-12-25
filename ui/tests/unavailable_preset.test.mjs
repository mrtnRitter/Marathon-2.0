import assert from 'node:assert/strict'
import test from 'node:test'

const presets_module = await import('../src/lib/presets.ts').catch(error => {
  if (error.code !== 'ERR_MODULE_NOT_FOUND' || !error.url?.endsWith('/presets.ts')) throw error
  return {}
})
const notices_module = await import('../src/lib/module_notices.ts').catch(error => {
  if (error.code !== 'ERR_MODULE_NOT_FOUND' || !error.url?.endsWith('/module_notices.ts')) throw error
  return {}
})
const { unavailable_preset_base } = presets_module
const { notice_hints } = notices_module
const available = typeof unavailable_preset_base === 'function' && typeof notice_hints === 'function'

if (!available) {
  test('unavailable preset behavior is available', () => assert.equal(available, true))
} else {
  const presets = [
    { id: 'standard-a', module_type_id: 'type-a', is_standard: true },
    { id: 'standard-b', module_type_id: 'type-b', is_standard: true },
  ]

  test('unavailable preset base respects admin and visible standard preset rules', () => {
    assert.deepEqual(unavailable_preset_base(presets, 'type-a', true), { ok: true, base_id: null })
    assert.deepEqual(unavailable_preset_base(presets, 'type-a', false), { ok: true, base_id: 'standard-a' })
    assert.deepEqual(unavailable_preset_base([], 'type-a', false), { ok: false })
    assert.deepEqual(unavailable_preset_base([presets[1]], 'type-a', false), { ok: false })
  })

  test('unavailable preset and profile notices use exact text', () => {
    const module_type = {
      settings: [
        { key: 'profiles', columns: [{ key: 'profile', type: 'profile' }] },
      ],
    }
    const module = { settings: { _preset: { id: 'preset-1', revision: 2 }, profiles: [{ profile: { id: 'profile-1', revision: 3 } }] } }
    const hints = notice_hints(module, module_type, [
      { kind: 'preset', id: 'preset-1', name: 'Cinema Look', current_revision: null, deleted: false, unavailable: true },
      { kind: 'profile', id: 'profile-1', name: 'Warm', current_revision: null, deleted: false, unavailable: true },
    ])
    assert.deepEqual(hints.map(({ kind, text }) => ({ kind, text })), [
      { kind: 'preset', text: 'Preset „Cinema Look“ ist für Dich nicht mehr freigegeben.' },
      { kind: 'profile', text: 'Profil „Warm“ ist für Dich nicht mehr freigegeben.' },
    ])
  })
}
