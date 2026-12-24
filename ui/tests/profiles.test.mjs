import assert from 'node:assert/strict'
import test from 'node:test'
import * as profile_rules from '../src/lib/profiles.ts'
import { accept_profile_update, choose_profile, column_profile_kind, default_profile_values, get_path, module_profile_refs, profile_hints, profile_name_taken, profile_options, profile_share_label, set_path } from '../src/lib/profiles.ts'

const profile_kind = {
  kind: 'transcode',
  label: 'Transcode-Profil',
  fields: [
    { key: 'container', label: 'Container', type: 'select', default: 'mp4', required: true },
    { key: 'video.bitrate', label: 'Bitrate', type: 'text', default: '10M', required: true },
    { key: 'faststart', label: 'Faststart', type: 'bool', default: true, required: true },
    { key: 'audio.codec', label: 'Codec', type: 'text' },
  ],
}

const profiles = [
  { id: 'p1', kind: 'transcode', name: 'Proxy' },
  { id: 'p2', kind: 'stream_specs', name: 'Proxy' },
]

test('get_path reads dotted keys and returns undefined for missing paths', () => {
  assert.equal(get_path({ video: { bitrate: '10M' } }, 'video.bitrate'), '10M')
  assert.equal(get_path({ video: {} }, 'video.bitrate'), undefined)
  assert.equal(get_path({}, 'video.bitrate'), undefined)
})

test('set_path creates nested records without changing sibling values or the input', () => {
  const values = { video: { codec: 'h264' }, container: 'mp4' }
  const updated = set_path(values, 'video.bitrate', '10M')
  assert.deepEqual(updated, { video: { codec: 'h264', bitrate: '10M' }, container: 'mp4' })
  assert.deepEqual(values, { video: { codec: 'h264' }, container: 'mp4' })
})

test('default_profile_values keeps defaults and omits empty optional fields', () => {
  assert.deepEqual(default_profile_values(profile_kind), {
    container: 'mp4', video: { bitrate: '10M' }, faststart: true,
  })
})

test('profile_name_taken trims and compares names case-insensitively within the same kind', () => {
  assert.equal(profile_name_taken(profiles, 'transcode', '  pRoXy '), true)
  assert.equal(profile_name_taken(profiles, 'stream_specs', 'proxy'), true)
  assert.equal(profile_name_taken(profiles, 'audible_sound', 'Proxy'), false)
  assert.equal(profile_name_taken(profiles, 'transcode', 'Proxy', 'p1'), false)
})

test('profile_share_label shows the shared label or an en dash', () => {
  assert.equal(profile_share_label({ shared: 'Alle' }), 'Alle')
  assert.equal(profile_share_label({ shared: '2 Nutzer' }), '2 Nutzer')
  assert.equal(profile_share_label({ shared: null }), '–')
})

const conditional_fields = [
  { key: 'video.enabled', type: 'bool', placement: 'top', default: true },
  { key: 'video.codec', type: 'select', default: 'h264', visible_if: { 'video.enabled': [true] } },
  { key: 'video.bitrate', type: 'text', visible_if: { 'video.codec': ['h264'], container: ['mp4'] } },
]

test('visible_profile_fields uses defaults for missing and empty optional values', () => {
  const keys = values => profile_rules.visible_profile_fields(conditional_fields, values).map(field => field.key)
  assert.deepEqual(keys({ container: 'mp4' }), ['video.enabled', 'video.codec', 'video.bitrate'])
  assert.deepEqual(keys({ container: 'mov' }), ['video.enabled', 'video.codec'])
  assert.deepEqual(keys({ container: 'mp4', video: { codec: null } }), ['video.enabled', 'video.codec', 'video.bitrate'])
})

test('visible_profile_fields hides dependents of a hidden condition field', () => {
  const values = { container: 'mp4', video: { enabled: false, codec: 'h264' } }
  assert.deepEqual(profile_rules.visible_profile_fields(conditional_fields, values), [conditional_fields[0]])
})

const timecode_fields = [
  { key: 'timecode.mode', type: 'select', options: ['Wie Quelle', 'Neu'], default: 'Wie Quelle' },
  { key: 'timecode.value', type: 'text', default: '00:00:00:00', visible_if: { 'timecode.mode': ['Neu'] } },
]

const container_field = { key: 'container', type: 'select', options: ['MP4', 'MXF'], default: 'MP4' }
const codec_field = {
  key: 'video.codec', type: 'select', options: ['H.264', 'DNxHD', 'DNxHR'], default: 'H.264',
  options_if: [
    { if: { container: ['MXF'] }, options: ['DNxHR', 'DNxHD'] },
    { if: { container: ['MXF', 'MP4'], 'video.enabled': [true] }, options: ['H.264'] },
  ],
}
const codec_fields = [container_field, { key: 'video.enabled', type: 'bool', default: true }, codec_field]

test('normalize_profile_values sets the start timecode when the field becomes visible', () => {
  const values = { timecode: { mode: 'Wie Quelle' } }
  assert.equal(profile_rules.normalize_profile_values(timecode_fields, values, 'change'), values)
  const changed = set_path(values, 'timecode.mode', 'Neu')
  assert.deepEqual(profile_rules.normalize_profile_values(timecode_fields, changed, 'change'), {
    timecode: { mode: 'Neu', value: '00:00:00:00' },
  })
})

test('normalize_profile_values fills visible defaults on load without correcting selections', () => {
  const fields = [
    ...codec_fields, ...timecode_fields,
    { key: 'details', type: 'text', default: 'shown', visible_if: { 'video.codec': ['H.264'] } },
    { key: 'optional', type: 'text', default: 'fallback' },
    { key: 'nullable', type: 'text', default: 'fallback' },
    { key: 'hint', type: 'info', default: 'ignored' },
  ]
  const values = { container: 'MXF', video: { codec: 'H.264' }, optional: '', nullable: null }
  assert.deepEqual(profile_rules.normalize_profile_values(fields, values, 'load'), {
    container: 'MXF', video: { enabled: true, codec: 'H.264' }, timecode: { mode: 'Wie Quelle' },
    details: 'shown', optional: '', nullable: null,
  })
})

test('normalize_profile_values replaces H.264 with DNxHD when the container changes to MXF', () => {
  const values = { container: 'MP4', video: { enabled: true, codec: 'H.264' } }
  const changed = set_path(values, 'container', 'MXF')
  assert.deepEqual(profile_rules.normalize_profile_values(codec_fields, changed, 'change'), {
    container: 'MXF', video: { enabled: true, codec: 'DNxHD' },
  })
  assert.deepEqual(profile_rules.normalize_profile_values(codec_fields, { container: 'MXF' }, 'change'), {
    container: 'MXF', video: { enabled: true, codec: 'DNxHD' },
  })
})

test('normalize_profile_values returns the input when neither mode changes any value', () => {
  const values = { container: 'MP4', video: { enabled: true, codec: 'H.264' } }
  assert.equal(profile_rules.normalize_profile_values(codec_fields, values, 'load'), values)
  assert.equal(profile_rules.normalize_profile_values(codec_fields, values, 'change'), values)
})

test('normalize_profile_values keeps the MXF/DNxHD input when the final values match', () => {
  const values = { container: 'MXF', video: { enabled: true, codec: 'DNxHD' } }
  assert.equal(profile_rules.normalize_profile_values(codec_fields, values, 'change'), values)

  const alternating_codec = {
    ...codec_field,
    options_if: [
      { if: { container: ['MXF'], 'video.codec': ['DNxHD'] }, options: ['DNxHR'] },
      { if: { container: ['MXF'], 'video.codec': ['DNxHR'] }, options: ['DNxHD'] },
    ],
  }
  const fields = [...codec_fields.slice(0, -1), alternating_codec]
  assert.equal(profile_rules.normalize_profile_values(fields, values, 'change'), values)
})

test('allowed_profile_options uses the first matching rule in descriptor option order', () => {
  assert.deepEqual(profile_rules.allowed_profile_options(codec_fields, { container: 'MXF' }, codec_field), ['DNxHD', 'DNxHR'])
})

test('allowed_profile_options falls back to all options when no rule matches', () => {
  const values = { container: '', video: { enabled: false } }
  assert.deepEqual(profile_rules.allowed_profile_options(codec_fields, values, codec_field), codec_field.options)
  assert.deepEqual(profile_rules.allowed_profile_options(codec_fields, { container: '' }, codec_field), ['H.264'])
})

test('allowed_profile_options does not match a rule with a hidden source', () => {
  const fields = [{ ...container_field, visible_if: { 'video.enabled': [true] } }, ...codec_fields.slice(1)]
  const values = { container: 'MXF', video: { enabled: false } }
  assert.deepEqual(profile_rules.allowed_profile_options(fields, values, codec_field), codec_field.options)
})

test('prune_profile_values removes hidden, info and empty optional fields but keeps undeclared values', () => {
  const fields = [...conditional_fields,
    { key: 'help.codec', type: 'info' },
    { key: 'option', type: 'text' },
    { key: 'empty', type: 'text' },
    { key: 'required', type: 'text', required: true },
    { key: 'level', type: 'number' },
  ]
  const values = {
    tool: 'transcode', container: 'mp4', video: { enabled: false, codec: 'h264', bitrate: '10M' },
    help: { codec: 'Info' }, option: null, empty: '', required: '', level: 0,
  }
  assert.deepEqual(profile_rules.prune_profile_values(fields, values), {
    tool: 'transcode', container: 'mp4', video: { enabled: false }, required: '', level: 0,
  })
  assert.deepEqual(values.video, { enabled: false, codec: 'h264', bitrate: '10M' })
  assert.deepEqual(values.help, { codec: 'Info' })
})

test('profile_save_blocked requires at least one enabled top checkbox when there are any', () => {
  const fields = [...conditional_fields, { key: 'audio.enabled', type: 'bool', placement: 'top' }]
  assert.equal(profile_rules.profile_save_blocked(fields, { video: { enabled: false }, audio: { enabled: false } }), true)
  assert.equal(profile_rules.profile_save_blocked(fields, { video: { enabled: false }, audio: { enabled: true } }), false)
  assert.equal(profile_rules.profile_save_blocked(fields, {}), false)
  assert.equal(profile_rules.profile_save_blocked(conditional_fields.slice(1), {}), false)
})


test('profile_top_checkbox_error asks for Video or Audio when neither is enabled', () => {
  const fields = [...conditional_fields, { key: 'audio.enabled', type: 'bool', placement: 'top' }]
  const disabled = { video: { enabled: false }, audio: { enabled: false } }
  assert.equal(profile_rules.profile_save_blocked(fields, disabled), true)
  assert.equal(profile_rules.profile_top_checkbox_error(fields, disabled), 'Video oder Audio auswählen')
  for (const track of ['video', 'audio']) {
    const values = { ...disabled, [track]: { enabled: true } }
    assert.equal(profile_rules.profile_top_checkbox_error(fields, values), null)
    assert.equal(profile_rules.profile_save_blocked(fields, values), false)
  }
  const in_container = fields.map(({ placement, ...field }) => ({ ...field, section: 'Container', row: 'streams' }))
  assert.equal(profile_rules.profile_top_checkbox_error(in_container, disabled), 'Video oder Audio auswählen')
  assert.equal(profile_rules.profile_save_blocked(in_container, disabled), true)
  assert.equal(profile_rules.profile_save_blocked(in_container, { video: { enabled: true } }), false)
})

const module_type = {
  id: 'module-1',
  settings: [
    { key: 'renditions', type: 'rows', columns: [
      { key: 'name', type: 'text' },
      { key: 'profile', type: 'profile', profile_kind: 'transcode' },
    ] },
    { key: 'checks', type: 'rows', columns: [
      { key: 'tool', type: 'select' },
      { key: 'profile', type: 'profile', profile_kind_from: 'tool' },
    ] },
  ],
}

test('column_profile_kind reads a fixed kind or derives it from the row', () => {
  assert.equal(column_profile_kind({ type: 'profile', profile_kind: 'transcode' }, {}), 'transcode')
  assert.equal(column_profile_kind({ type: 'profile', profile_kind_from: 'tool' }, { tool: 'stream_specs' }), 'stream_specs')
  assert.equal(column_profile_kind({ type: 'profile', profile_kind_from: 'tool' }, { tool: '' }), null)
  assert.equal(column_profile_kind({ type: 'text' }, {}), null)
})

test('profile_options sorts usable profiles and retains a referenced unavailable profile', () => {
  const usable = [
    { id: 'z', kind: 'transcode', name: 'Zulu', revision: 2 },
    { id: 'a', kind: 'transcode', name: 'alpha', revision: 4 },
    { id: 'other', kind: 'stream_specs', name: 'Other', revision: 1 },
  ]
  const current = { id: 'old', revision: 3 }
  const refs = { old: { name: 'Legacy proxy', kind: 'transcode', module_type_id: 'module-1', current_revision: 5, deleted: true } }
  const options = profile_options(usable, 'transcode', current, refs)
  assert.deepEqual(options.map(option => option.label), ['Kein Profil', 'alpha', 'Zulu', 'Legacy proxy'])
  assert.deepEqual(options.at(-1).reference, current)
  assert.equal(options.at(-1).profile, null)
})

test('module_profile_refs collects unique references from profile columns', () => {
  const settings = {
    renditions: [
      { name: 'Proxy', profile: { id: 'p1', revision: 2 } },
      { name: 'Master', profile: { id: 'p1', revision: 2 } },
      { name: 'No profile', profile: null },
    ],
    checks: [{ tool: 'stream_specs', profile: { id: 'p2', revision: 1 } }],
  }
  assert.deepEqual(module_profile_refs(module_type, settings), [
    { id: 'p1', revision: 2 }, { id: 'p2', revision: 1 },
  ])
})

test('choose_profile reuses a module revision and otherwise selects the current revision', () => {
  const settings = { renditions: [{ name: 'Proxy', profile: { id: 'p1', revision: 2 } }, { name: 'Other', profile: null }] }
  const profile = { id: 'p1', kind: 'transcode', name: 'Proxy', revision: 5 }
  assert.deepEqual(choose_profile(settings, 'renditions', 1, profile, module_type), {
    renditions: [settings.renditions[0], { name: 'Other', profile: { id: 'p1', revision: 2 } }],
  })
  assert.deepEqual(choose_profile(settings, 'renditions', 1, { ...profile, id: 'p2' }, module_type).renditions[1].profile, { id: 'p2', revision: 5 })
  assert.equal(choose_profile(settings, 'renditions', 0, null, module_type).renditions[0].profile, null)
})

test('accept_profile_update advances every matching reference without mutating settings', () => {
  const settings = {
    renditions: [
      { profile: { id: 'p1', revision: 2 } },
      { profile: { id: 'p1', revision: 3 } },
      { profile: { id: 'p2', revision: 1 } },
    ],
    checks: [{ tool: 'stream_specs', profile: { id: 'p1', revision: 1 } }],
  }
  const updated = accept_profile_update(settings, module_type, 'p1', 5)
  assert.deepEqual(updated.renditions.map(row => row.profile), [
    { id: 'p1', revision: 5 }, { id: 'p1', revision: 5 }, { id: 'p2', revision: 1 },
  ])
  assert.deepEqual(updated.checks[0].profile, { id: 'p1', revision: 5 })
  assert.deepEqual(settings.renditions[0].profile, { id: 'p1', revision: 2 })
  assert.deepEqual(settings.checks[0].profile, { id: 'p1', revision: 1 })
})

test('module_revision_hints allows accepting visible locked profiles but omits hidden profiles', () => {
  const module = { settings: { renditions: [{ profile: { id: 'p1', revision: 2 } }], checks: [] }, preset: null }
  const refs = { p1: { name: 'Proxy', current_revision: 5, deleted: false } }
  const locked = profile_rules.module_revision_hints(module, module_type, refs, {
    profile_setting: () => ({ hidden: false, locked: true }),
  })
  assert.deepEqual(locked, [{ kind: 'profile', id: 'p1', text: 'Profil „Proxy“ wurde geändert.', accept_revision: 5 }])
  assert.deepEqual(profile_rules.module_revision_hints(module, module_type, refs, {
    profile_setting: () => ({ hidden: true, locked: true }),
  }), [])
})

test('profile_hints distinguishes changed and deleted profile references', () => {
  const refs = [{ id: 'p1', revision: 2 }, { id: 'p2', revision: 4 }, { id: 'p3', revision: 1 }]
  const info = {
    p1: { name: 'Proxy', current_revision: 3, deleted: false },
    p2: { name: 'Old checks', current_revision: 4, deleted: true },
    p3: { name: 'Current', current_revision: 1, deleted: false },
  }
  assert.deepEqual(profile_hints(refs, info), [
    { id: 'p1', text: 'Profil „Proxy“ wurde geändert.', can_accept: true },
    { id: 'p2', text: 'Profil „Old checks“ wurde gelöscht.', can_accept: false },
  ])
})

test('optional empty condition uses default for visibility and pruning', () => {
  const fields = [
    { key: 'mode', type: 'select', default: 'keep', options: ['keep', 'hide'] },
    { key: 'detail', type: 'text', required: true, visible_if: { mode: ['keep'] } },
  ]
  for (const values of [{ mode: '', detail: 'x' }, { mode: null, detail: 'x' }, { detail: 'x' }]) {
    assert.deepEqual(profile_rules.visible_profile_fields(fields, values), fields)
    assert.deepEqual(profile_rules.prune_profile_values(fields, values), { detail: 'x' })
  }
})

test('profile_required_errors marks only visible required value fields that are empty', () => {
  const fields = [
    { key: 'enabled', type: 'bool', required: true, default: false },
    { key: 'info', type: 'info', required: true },
    { key: 'optional', type: 'text' },
    { key: 'hidden', type: 'text', required: true, visible_if: { enabled: [true] } },
    { key: 'video.bitrate', type: 'text', required: true, default: '10' },
    { key: 'video.height', type: 'number', required: true },
    { key: 'video.width', type: 'number', required: true },
    { key: 'container', type: 'select', required: true },
  ]
  const values = { video: { bitrate: '', height: null, width: 0 } }
  assert.deepEqual(profile_rules.profile_required_errors(fields, values), {
    'video.bitrate': 'Pflichtfeld', 'video.height': 'Pflichtfeld', container: 'Pflichtfeld',
  })
})
