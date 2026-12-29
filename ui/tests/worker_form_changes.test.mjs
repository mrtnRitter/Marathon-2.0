import assert from 'node:assert/strict'
import test from 'node:test'
import { worker_form_changed } from '../src/lib/worker_form_changes.ts'

const availability_config = {
  schedule: { enabled: false, days: { mon: [], tue: [], wed: [], thu: [], fri: [], sat: [], sun: [] } },
  idle: { enabled: false, minutes: 5, max_cpu_percent: 80, max_ram_percent: 80, max_gpu_percent: 80 },
  blocked_processes: [],
}

const worker = {
  id: 'worker-1',
  name: 'Worker One',
  skills: ['transcode'],
  capabilities: ['transcode', 'analyse'],
  availability_config,
}
const form = { name: worker.name, skills: [...worker.skills], availability_config }
const path_mappings = [{ share: '\\\\server\\share', local: '/mnt/share' }]

function has_changes(form_value = form, mappings = path_mappings) {
  return worker_form_changed(form_value, worker, path_mappings, mappings)
}

test('worker form reports no change for the loaded values', () => {
  assert.equal(has_changes(), false)
})

test('worker form reports and clears name changes', () => {
  assert.equal(has_changes({ ...form, name: 'Renamed' }), true)
  assert.equal(has_changes(), false)
})

test('worker form reports and clears skill changes', () => {
  assert.equal(has_changes({ ...form, skills: ['analyse'] }), true)
  assert.equal(has_changes(), false)
})

test('worker form reports and clears availability changes', () => {
  assert.equal(has_changes({ ...form, availability_config: { ...availability_config, idle: { ...availability_config.idle, minutes: 10 } } }), true)
  assert.equal(has_changes(), false)
})

test('worker form reports and clears path mapping changes', () => {
  const changed = [{ share: '\\\\server\\share', local: '/media/share' }]
  assert.equal(has_changes(form, changed), true)
  assert.equal(has_changes(), false)
})
