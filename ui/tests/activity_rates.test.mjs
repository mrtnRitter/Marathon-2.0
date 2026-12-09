import assert from 'node:assert/strict'
import test from 'node:test'
import { activity_window_options, rate_cell } from '../src/lib/activity_rates.ts'

test('rate_cell formats known rates and renders empty values as a dash', () => {
  assert.equal(rate_cell(12.34, 'MB/s'), '12,3 MB/s')
  assert.equal(rate_cell(null, null), '–')
})

test('activity_window_options lists supported windows in display order', () => {
  assert.deepEqual(activity_window_options, [
    { value: 'start', label: 'Seit Start' },
    { value: 'day', label: 'Tag' },
    { value: 'hour', label: 'Stunde' },
    { value: 'minute', label: 'Minute' },
  ])
})
