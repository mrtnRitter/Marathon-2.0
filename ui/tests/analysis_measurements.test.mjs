import assert from 'node:assert/strict'
import test from 'node:test'
import { prepare_analysis_measurements } from '../src/lib/analysis_measurements.ts'

test('formats audio tracks and channels with localized values without inventing missing peaks', () => {
  const rows = prepare_analysis_measurements({
    audio: { tracks: [
      { track_index: 0, peak_dbfs: -6, channel_measurements: [
        { channel_index: 0, active_percent: 75, digital_silence: false },
        { channel_index: 1, digital_silence: true },
      ] },
      { track_index: 1, channel_measurements: [{ channel_index: 0, active_percent: 0, digital_silence: true }] },
    ] },
  })

  assert.ok(rows.some(row => row.area === 'Audio' && row.track === '1' && row.measurement === 'Spitzenpegel' && row.value === '-6 dBFS'))
  assert.ok(rows.some(row => row.area === 'Audio' && row.track === '1' && row.channel === '1' && row.measurement === 'Aktiver Anteil' && row.value === '75 %'))
  assert.ok(rows.some(row => row.area === 'Audio' && row.track === '1' && row.channel === '1' && row.measurement === 'Digitale Stille' && row.value === 'Nein'))
  assert.ok(rows.some(row => row.area === 'Audio' && row.track === '1' && row.channel === '2' && row.measurement === 'Digitale Stille' && row.value === 'Ja'))
  assert.ok(rows.some(row => row.area === 'Audio' && row.track === '2' && row.channel === '1' && row.measurement === 'Aktiver Anteil' && row.value === '0 %'))
  assert.ok(!rows.some(row => row.area === 'Audio' && row.track === '1' && row.channel === '2' && row.measurement === 'Spitzenpegel'))
})

test('formats generic reference-frame measurements and preserves zero timestamp', () => {
  const rows = prepare_analysis_measurements({
    source: { size_bytes: 0, custom_label: 'Master', negative_measure: -2 },
    reference_frame: { similarity: 0.8, time_s: 0, samples: 12, stream_index: 2 },
  })

  assert.ok(rows.some(row => row.area === 'Quelle' && row.measurement === 'Dateigröße' && row.value === '0 Bytes'))
  assert.ok(rows.some(row => row.area === 'Quelle' && row.measurement === 'Custom Label' && row.value === 'Master'))
  assert.ok(rows.some(row => row.area === 'Referenzbild' && row.measurement === 'Ähnlichkeit' && row.value === '80 %'))
  assert.ok(rows.some(row => row.area === 'Referenzbild' && row.measurement === 'Fundzeit' && row.value === '0 Sekunden'))
  assert.ok(rows.some(row => row.area === 'Referenzbild' && row.measurement === 'Abtastungen' && row.value === '12'))
  assert.ok(rows.some(row => row.area === 'Referenzbild' && row.measurement === 'Streamindex' && row.value === '2'))
})

test('reports known empty track lists and ignores missing or non-finite measurements', () => {
  const rows = prepare_analysis_measurements({
    audio: { tracks: [] },
    video: { tracks: [] },
    reference_frame: { unavailable: null, invalid_number: Number.NaN },
  })

  assert.ok(rows.some(row => row.area === 'Audio' && row.value === 'Keine Tonspur'))
  assert.ok(rows.some(row => row.area === 'Video' && row.value === 'Keine Videospur'))
  assert.equal(rows.some(row => row.measurement.includes('unavailable') || row.measurement.includes('invalid')), false)
})
