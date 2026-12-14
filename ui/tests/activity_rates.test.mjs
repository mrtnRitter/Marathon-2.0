import assert from 'node:assert/strict'
import test from 'node:test'
import {
  activity_query,
  activity_window_options,
  default_activity_windows,
  parse_activity_windows,
  rate_cell,
} from '../src/lib/activity_rates.ts'

test('rate_cell formats known rates and renders empty values as a dash', () => {
  assert.equal(rate_cell(12.34, 'MB/s'), '12,3 MB/s')
  assert.equal(rate_cell(null, null), '–')
})

test('activity windows default to start and recover from invalid stored values', () => {
  const defaults = { jobs: 'start', assets: 'start', workers: 'start', logs: 'start' }
  assert.deepEqual(default_activity_windows, defaults)
  assert.deepEqual(parse_activity_windows(null), defaults)
  assert.deepEqual(parse_activity_windows('kaputt'), defaults)
  assert.deepEqual(parse_activity_windows('[]'), defaults)
})

test('parse_activity_windows preserves valid values and defaults missing values', () => {
  assert.deepEqual(parse_activity_windows('{"logs":"day","jobs":"week"}'), {
    jobs: 'start', assets: 'start', workers: 'start', logs: 'day',
  })
})

test('activity_query omits defaults and includes only selected windows in tab order', () => {
  assert.equal(activity_query(default_activity_windows), '')
  assert.equal(activity_query({ ...default_activity_windows, assets: 'minute', logs: 'hour' }), '?assets_window=minute&logs_window=hour')
})

test('activity_window_options lists supported windows in display order', () => {
  assert.deepEqual(activity_window_options, [
    { value: 'start', label: 'Seit Start' },
    { value: 'day', label: 'Letzter Tag' },
    { value: 'hour', label: 'Letzte Stunde' },
    { value: 'minute', label: 'Letzte Minute' },
  ])
})
