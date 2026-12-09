import assert from 'node:assert/strict'
import test from 'node:test'
import { prepare_asset_report } from '../src/lib/asset_reports.ts'

test('prepare_asset_report flattens failures, passing checks and info lines', () => {
  const prepared = prepare_asset_report({
    passed: false,
    checks: [
      {
        tool: 'stream_specs', profile: 'video_1080p_10mbit', status: 'nicht bestanden',
        failures: [{ criterion: 'width', expected: '1920', actual: '1280', stream: 0, channel: 1, tc: '00:00:01:00' }],
        info: ['Prüfung abgeschlossen'],
      },
      { tool: 'digital_silence', profile: 'keine_stille', status: 'bestanden', failures: [], info: [] },
    ],
  })

  assert.deepEqual(prepared.rows, [
    {
      id: '0-0', check: 'stream_specs(video_1080p_10mbit)', status: 'nicht bestanden',
      criterion: 'width', expected: '1920', actual: '1280', stream: 0, channel: 1, tc: '00:00:01:00',
    },
    {
      id: '1-0', check: 'digital_silence(keine_stille)', status: 'bestanden',
      criterion: '', expected: '', actual: '', stream: null, channel: null, tc: null,
    },
  ])
  assert.deepEqual(prepared.info, ['Prüfung abgeschlossen'])
})
