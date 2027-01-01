export interface AnalysisMeasurementRow {
  id: string
  area: string
  track: string
  channel: string
  measurement: string
  value: string
}

const area_labels: Record<string, string> = { audio: 'Audio', video: 'Video', reference_frame: 'Referenzbild', source: 'Quelle' }
const field_labels: Record<string, string> = {
  active_percent: 'Aktiver Anteil', audible: 'Hörbarer Ton', avg_frame_rate_fps: 'Durchschnittliche Bildrate',
  bitrate_bps: 'Bitrate', bottom_px: 'Unterer Schwarzrand', channel_layout: 'Kanalanordnung', channels: 'Kanäle',
  codec: 'Codec', digital_silence: 'Digitale Stille', duration_s: 'Dauer', field_order: 'Zeilenfolge', height: 'Höhe',
  integrated_lufs: 'Integrierte Lautheit', peak_dbfs: 'Spitzenpegel', pixel_format: 'Pixelformat',
  r_frame_rate_fps: 'Bildrate', sample_rate_hz: 'Abtastrate', samples: 'Abtastungen', similarity: 'Ähnlichkeit',
  similarity_percent: 'Ähnlichkeit', size_bytes: 'Dateigröße', stream_index: 'Streamindex', time_s: 'Fundzeit',
  top_px: 'Oberer Schwarzrand', true_peak_dbtp: 'True Peak', width: 'Breite',
}
const field_units: Record<string, string> = {
  active_percent: '%', avg_frame_rate_fps: 'fps', bitrate_bps: 'bps', bottom_px: 'Pixel', duration_s: 'Sekunden',
  height: 'Pixel', integrated_lufs: 'LUFS', peak_dbfs: 'dBFS', r_frame_rate_fps: 'fps', sample_rate_hz: 'Hz',
  similarity_percent: '%', size_bytes: 'Bytes', time_s: 'Sekunden', top_px: 'Pixel', true_peak_dbtp: 'dBTP', width: 'Pixel',
}
const ignored_fields = new Set(['track_index', 'channel_index', 'tracks', 'channel_measurements'])

function _record(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : null
}

function _field_label(key: string): string {
  if (field_labels[key]) return field_labels[key]
  return key.replace(/_/g, ' ').replace(/\b\w/g, letter => letter.toUpperCase())
}

function _number_text(value: number): string {
  return new Intl.NumberFormat('de-DE', { maximumFractionDigits: 3 }).format(value)
}

function _value_text(key: string, value: unknown): string | null {
  if (typeof value === 'boolean') return value ? 'Ja' : 'Nein'
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return null
    const number = key === 'similarity' ? value * 100 : value
    const unit = key === 'similarity' ? '%' : field_units[key]
    return _number_text(number) + (unit ? ' ' + unit : '')
  }
  if (typeof value === 'string' && value.trim()) return value.trim()
  return null
}

/** Flatten supported analysis metadata into readable table rows. */
export function prepare_analysis_measurements(value: unknown): AnalysisMeasurementRow[] {
  const analysis = _record(value)
  if (!analysis) return []
  const rows: AnalysisMeasurementRow[] = []
  const append_values = (input: Record<string, unknown>, area: string, track: string, channel: string, prefix = ''): void => {
    for (const [key, item] of Object.entries(input)) {
      if (ignored_fields.has(key) || item === null || item === undefined) continue
      const path = prefix ? prefix + ' · ' + _field_label(key) : _field_label(key)
      const nested = _record(item)
      if (nested) {
        append_values(nested, area, track, channel, path)
        continue
      }
      if (Array.isArray(item)) {
        item.forEach((entry, index) => {
          const text = _value_text(key, entry)
          if (text !== null) rows.push({ id: area + '-' + track + '-' + channel + '-' + path + '-' + index, area, track, channel, measurement: path + ' ' + (index + 1), value: text })
        })
        continue
      }
      const text = _value_text(key, item)
      if (text !== null) rows.push({ id: area + '-' + track + '-' + channel + '-' + path + '-' + rows.length, area, track, channel, measurement: path, value: text })
    }
  }

  for (const [section, label] of Object.entries(area_labels)) {
    const data = _record(analysis[section])
    if (!data) continue
    const tracks = data.tracks
    if ((section === 'audio' || section === 'video') && Array.isArray(tracks) && tracks.length === 0) {
      rows.push({ id: section + '-no-tracks', area: label, track: '–', channel: '–', measurement: 'Spur', value: section === 'audio' ? 'Keine Tonspur' : 'Keine Videospur' })
    }
    append_values(data, label, '–', '–')
    if (!Array.isArray(tracks)) continue
    for (const track_value of tracks) {
      const track_data = _record(track_value)
      if (!track_data) continue
      const track_index = track_data.track_index
      const track = typeof track_index === 'number' && Number.isInteger(track_index) && track_index >= 0 ? String(track_index + 1) : '–'
      append_values(track_data, label, track, '–')
      if (!Array.isArray(track_data.channel_measurements)) continue
      for (const channel_value of track_data.channel_measurements) {
        const channel_data = _record(channel_value)
        if (!channel_data) continue
        const channel_index = channel_data.channel_index
        const channel = typeof channel_index === 'number' && Number.isInteger(channel_index) && channel_index >= 0 ? String(channel_index + 1) : '–'
        append_values(channel_data, label, track, channel)
      }
    }
  }
  return rows
}
