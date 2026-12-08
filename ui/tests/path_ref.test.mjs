import assert from 'node:assert/strict'
import test from 'node:test'
import {
  path_chip,
  path_location,
  selected_path_ref,
  to_path_ref,
  translate_mapped,
  typed_path_ref,
} from '../src/lib/path_ref.ts'

test('path_location classifies trimmed UNC paths as network paths', () => {
  assert.equal(path_location('\\\\server\\share'), 'network')
  assert.equal(path_location('  \\\\server\\share  '), 'network')
  assert.equal(path_location('D:\\Ingest'), 'local')
  assert.equal(path_location('/mnt/ingest'), 'local')
})

test('to_path_ref handles strings, path objects, and invalid values', () => {
  assert.deepEqual(to_path_ref('D:\\Ingest'), { location: 'local', worker_id: null, path: 'D:\\Ingest' })
  assert.deepEqual(to_path_ref('\\\\server\\share'), { location: 'network', worker_id: null, path: '\\\\server\\share' })
  assert.deepEqual(to_path_ref({ path: 'D:\\Ingest', worker_id: 'wrk_1', location: 'network' }), {
    location: 'local', worker_id: 'wrk_1', path: 'D:\\Ingest',
  })
  assert.deepEqual(to_path_ref({ path: '\\\\server\\share', worker_id: 'wrk_1' }), {
    location: 'network', worker_id: null, path: '\\\\server\\share',
  })
  assert.deepEqual(to_path_ref({ path: 'D:\\Ingest', worker_id: '' }), { location: 'local', worker_id: null, path: 'D:\\Ingest' })
  for (const value of [null, undefined, 42, {}, { path: 42 }, []]) {
    assert.deepEqual(to_path_ref(value), { location: 'local', worker_id: null, path: '' })
  }
})

test('typed_path_ref creates a path reference without a worker', () => {
  assert.deepEqual(typed_path_ref('\\\\server\\share'), {
    location: 'network', worker_id: null, path: '\\\\server\\share',
  })
  assert.deepEqual(typed_path_ref('D:\\Ingest'), { location: 'local', worker_id: null, path: 'D:\\Ingest' })
})

test('translate_mapped matches drives case-insensitively and preserves subpaths', () => {
  const mapped = [{ drive: 'z:', unc: '\\\\srv\\share\\' }]
  assert.equal(translate_mapped('Z:\\', mapped), '\\\\srv\\share')
  assert.equal(translate_mapped('Z:\\a\\b', mapped), '\\\\srv\\share\\a\\b')
  assert.equal(translate_mapped('z:\\Ingest', mapped), '\\\\srv\\share\\Ingest')
  assert.equal(translate_mapped('Z:', mapped), null)
  assert.equal(translate_mapped('Y:\\Ingest', mapped), null)
})

test('selected_path_ref maps worker drives or retains the selected worker', () => {
  assert.deepEqual(selected_path_ref('Z:\\Ingest', { worker_id: 'wrk_1' }, [{ drive: 'z:', unc: '\\\\srv\\share\\' }]), {
    location: 'network', worker_id: null, path: '\\\\srv\\share\\Ingest',
  })
  assert.deepEqual(selected_path_ref('D:\\Ingest', { worker_id: 'wrk_1' }), {
    location: 'local', worker_id: 'wrk_1', path: 'D:\\Ingest',
  })
  assert.deepEqual(selected_path_ref('D:\\Ingest'), { location: 'local', worker_id: null, path: 'D:\\Ingest' })
  assert.deepEqual(selected_path_ref('\\\\server\\share', { worker_id: 'wrk_1' }), {
    location: 'network', worker_id: null, path: '\\\\server\\share',
  })
})

test('path_chip labels local worker states and omits network paths', () => {
  assert.equal(path_chip({ location: 'network', worker_id: null, path: '\\\\srv\\share' }, {}), null)
  assert.equal(path_chip({ location: 'local', worker_id: 'wrk_1', path: 'D:\\Ingest' }, { wrk_1: 'Rechner 1' }), '[Rechner 1]')
  assert.equal(path_chip({ location: 'local', worker_id: 'missing', path: 'D:\\Ingest' }, {}), '[Unbekannter Rechner]')
  assert.equal(path_chip({ location: 'local', worker_id: null, path: 'D:\\Ingest' }, {}), '[Kein Rechner]')
})
