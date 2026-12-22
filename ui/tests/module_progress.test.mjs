import assert from 'node:assert/strict'
import test from 'node:test'
import { readFile } from 'node:fs/promises'
import {
  effective_progress_view, format_eta, format_percent, format_rate, format_scan, format_wait, load_progress_view,
  next_available_progress_view, next_progress_view, progress_fill, progress_label, progress_view_key, save_progress_view,
  start_progress_polling,
} from '../src/lib/module_progress.ts'

function create_timers() {
  const timers = []
  return {
    timers,
    set_timer(callback, delay) {
      const timer = { callback, delay, cleared: false }
      timers.push(timer)
      return timer
    },
    clear_timer(timer) { timer.cleared = true },
    run(delay) {
      const timer = timers.find(item => !item.cleared && item.delay === delay)
      assert.ok(timer, 'expected an active timer with the requested delay')
      timer.cleared = true
      timer.callback()
    },
    active() { return timers.filter(timer => !timer.cleared) },
  }
}

async function flush_microtasks() {
  for (let i = 0; i < 8; i++) await Promise.resolve()
}

function polling_options(timers, overrides = {}) {
  return {
    interval_ms: 10,
    timeout_ms: 5,
    set_timer: timers.set_timer,
    clear_timer: timers.clear_timer,
    is_visible: () => true,
    ...overrides,
  }
}

test('format_rate formats supported units with German decimal separators', () => {
  assert.equal(format_rate(12.34, 'MB/s'), '12,3 MB/s')
  assert.equal(format_rate(24.6, 'fps'), '25 fps')
  assert.equal(format_rate(1.25, 'x'), '1,3x')
  assert.equal(format_rate(null, 'MB/s'), null)
  assert.equal(format_rate(3, 'unknown'), null)
})

test('format_eta rounds up, formats hours, and clamps negative values', () => {
  assert.equal(format_eta(65), 'ETA 1:05')
  assert.equal(format_eta(5), 'ETA 0:05')
  assert.equal(format_eta(3725), 'ETA 1:02:05')
  assert.equal(format_eta(-1), 'ETA 0:00')
  assert.equal(format_eta(null), null)
})

test('format_percent floors and clamps progress', () => {
  assert.equal(format_percent(0.426), '42 %')
  assert.equal(format_percent(-1), '0 %')
  assert.equal(format_percent(2), '100 %')
  assert.equal(format_percent(null), null)
})

test('format_wait rounds up and permits unbounded minutes', () => {
  assert.equal(format_wait(7.2), '8 s')
  assert.equal(format_wait(3725), '62:05')
  assert.equal(format_wait(null), null)
})

test('format_scan rounds elapsed seconds down', () => {
  assert.equal(format_scan(12.9), '12 s')
  assert.equal(format_scan(null), null)
})

test('progress labels and fill reflect each entry kind and clamp the fill', () => {
  const job = { kind: 'job', running: 2, done: 0.426, rate: 12.34, unit: 'MB/s', eta_s: 65 }
  assert.equal(progress_label(job, 'rate'), '12,3 MB/s')
  assert.equal(progress_label(job, 'eta'), 'ETA 1:05')
  assert.equal(progress_label(job, 'percent'), '42 %')
  assert.equal(progress_label({ kind: 'wait', running: 1, remaining_s: 7.2, done: 0.5 }, 'rate'), '8 s')
  assert.equal(progress_label({ kind: 'scan', elapsed_s: 12.9 }, 'percent'), '12 s')
  assert.equal(progress_fill(job), 0.426)
  assert.equal(progress_fill({ kind: 'wait', running: 1, remaining_s: 0, done: 2 }), 1)
  assert.equal(progress_fill({ kind: 'job', running: 1, done: -1, rate: null, unit: null, eta_s: null }), 0)
  assert.equal(progress_fill({ kind: 'scan', elapsed_s: 12 }), null)
  assert.equal(progress_fill({ kind: 'wait', running: 1, remaining_s: 2, done: null }), null)
})

test('missing ETA falls back to percent and cycling skips unavailable ETA', () => {
  const entry = { kind: 'job', running: 1, done: 0.5, rate: 10, unit: 'MB/s', eta_s: null }
  const shown = effective_progress_view(entry, 'eta')
  assert.equal(shown, 'percent')
  assert.equal(progress_label(entry, shown), '50 %')
  assert.equal(next_available_progress_view(entry, 'percent'), 'rate')
  assert.equal(next_available_progress_view(entry, 'rate'), 'percent')
})

test('percent-only job keeps percent as its effective view', () => {
  const entry = { kind: 'job', running: 1, done: 0.5, rate: null, unit: null, eta_s: null }
  assert.equal(effective_progress_view(entry, 'rate'), 'percent')
  assert.equal(effective_progress_view(entry, 'eta'), 'percent')
  assert.equal(effective_progress_view(entry, 'percent'), 'percent')
})

test('cycling stays on percent when it is the only available job value', () => {
  const entry = { kind: 'job', running: 1, done: 0.5, rate: null, unit: null, eta_s: null }
  assert.equal(next_available_progress_view(entry, 'percent'), 'percent')
})

test('missing rate falls back to percent without changing the stored choice', () => {
  const entry = { kind: 'job', running: 1, done: 0.5, rate: null, unit: null, eta_s: null }
  const stored = 'rate'
  const shown = effective_progress_view(entry, stored)
  assert.equal(shown, 'percent')
  assert.equal(stored, 'rate')
})

test('no available job values has no effective view or label', () => {
  const entry = { kind: 'job', running: 1, done: null, rate: null, unit: null, eta_s: null }
  const shown = effective_progress_view(entry, 'eta')
  assert.equal(shown, null)
  assert.equal(shown === null ? null : progress_label(entry, shown), null)
})

test('non-job entries keep their requested view and label', () => {
  const entry = { kind: 'wait', running: 1, remaining_s: 7, done: 0.5 }
  assert.equal(effective_progress_view(entry, 'eta'), 'eta')
  assert.equal(next_available_progress_view(entry, 'eta'), 'eta')
  assert.equal(progress_label(entry, 'eta'), '7 s')
})

test('next_progress_view cycles through rate, eta, and percent', () => {
  assert.equal(next_progress_view('rate'), 'eta')
  assert.equal(next_progress_view('eta'), 'percent')
  assert.equal(next_progress_view('percent'), 'rate')
})

test('progress view storage uses a scoped key and safely falls back on invalid or inaccessible storage', () => {
  assert.equal(progress_view_key('workflow', 'module'), 'marathon.progress_view.workflow.module')
  assert.equal(load_progress_view({ getItem: () => 'percent' }, 'key'), 'percent')
  assert.equal(load_progress_view({ getItem: () => 'invalid' }, 'key'), 'rate')
  assert.equal(load_progress_view({ getItem: () => { throw new Error('blocked') } }, 'key'), 'rate')
  assert.doesNotThrow(() => save_progress_view({ setItem: () => { throw new Error('blocked') } }, 'key', 'eta'))
})

test('polling times out hanging loads and waits a full interval before the next load', async () => {
  const timers = create_timers()
  const results = []
  const signals = []
  let loads = 0
  const polling = start_progress_polling(polling_options(timers, {
    load: signal => { loads++; signals.push(signal); return new Promise(() => {}) },
    on_result: value => results.push(value),
  }))

  assert.equal(loads, 1)
  assert.equal(timers.active().length, 1)
  timers.run(5)
  await flush_microtasks()
  assert.equal(signals[0].aborted, true)
  assert.deepEqual(results, [null])
  assert.equal(loads, 1)
  assert.deepEqual(timers.active().map(timer => timer.delay), [10])
  timers.run(10)
  assert.equal(loads, 2)
  polling.stop()
})

test('polling discards a late response after stop', async () => {
  const timers = create_timers()
  const results = []
  let resolve_load
  let signal
  const polling = start_progress_polling(polling_options(timers, {
    load: value => { signal = value; return new Promise(resolve => { resolve_load = resolve }) },
    on_result: value => results.push(value),
  }))

  polling.stop()
  resolve_load('late')
  await flush_microtasks()
  assert.equal(signal.aborted, true)
  assert.deepEqual(results, [])
  assert.deepEqual(timers.active(), [])
})

test('polling reports load errors and continues after the interval', async () => {
  const timers = create_timers()
  const results = []
  let loads = 0
  const polling = start_progress_polling(polling_options(timers, {
    load: () => ++loads === 1 ? Promise.reject(new Error('offline')) : Promise.resolve('ok'),
    on_result: value => results.push(value),
  }))

  await flush_microtasks()
  assert.deepEqual(results, [null])
  assert.equal(loads, 1)
  timers.run(10)
  await flush_microtasks()
  assert.deepEqual(results, [null, 'ok'])
  assert.equal(loads, 2)
  polling.stop()
})

test('polling waits while hidden and wake starts immediately when visible', async () => {
  const timers = create_timers()
  const results = []
  let visible = false
  let loads = 0
  const polling = start_progress_polling(polling_options(timers, {
    is_visible: () => visible,
    load: async () => ++loads,
    on_result: value => results.push(value),
  }))

  assert.equal(loads, 0)
  assert.deepEqual(timers.active(), [])
  visible = true
  polling.wake()
  await flush_microtasks()
  assert.equal(loads, 1)
  assert.deepEqual(results, [1])
  polling.stop()
})

test('stop aborts a running load and leaves no timers or results', async () => {
  const timers = create_timers()
  const results = []
  let signal
  const polling = start_progress_polling(polling_options(timers, {
    load: value => { signal = value; return new Promise(() => {}) },
    on_result: value => results.push(value),
  }))

  polling.stop()
  await flush_microtasks()
  assert.equal(signal.aborted, true)
  assert.deepEqual(results, [])
  assert.deepEqual(timers.active(), [])
})

test('workflow progress keeps the editor memoized with stable callbacks', async () => {
  const source = await readFile(new URL('../src/features/workflow-editor/WorkflowCanvas.tsx', import.meta.url), 'utf8')
  assert.match(source, /const MemoizedEditor = memo\(Editor\)/)
  assert.match(source, /const change_mode = useCallback\(/)
  assert.match(source, /const stable_retry_lock = useCallback\(/)
  assert.match(source, /const handle_saved = useCallback\(/)
  assert.match(source, /<MemoizedEditor\b/)
})


test('progress is right-aligned inside the module type row and shares its typography', async () => {
  const editor = new URL('../src/features/workflow-editor/', import.meta.url)
  const source = await readFile(new URL('ModuleNode.tsx', editor), 'utf8')
  const css = await readFile(new URL('editor.css', editor), 'utf8')
  const type_row = source.match(/<div className="module-node-type">([\s\S]*?)<\/div>/)?.[1] ?? ''
  assert.match(type_row, /\{module_type\.name\}/)
  assert.match(type_row, /className="module-node-progress nodrag nopan"/)
  assert.match(type_row, /className="module-node-progress"/)
  assert.match(css, /\.module-node-type\s*\{[^}]*font-size:\s*var\(--font-size-xs\);[^}]*color:\s*var\(--text-dim\);/)
  const progress_style = css.match(/^\.module-node-progress\s*\{([^}]+)\}/m)?.[1] ?? ''
  assert.match(progress_style, /font:\s*inherit;/)
  assert.match(progress_style, /color:\s*inherit;/)
  assert.match(progress_style, /margin-inline-start:\s*auto;/)
})

test('progress does not change the header, name, description, or warning layout', async () => {
  const css = await readFile(new URL('../src/features/workflow-editor/editor.css', import.meta.url), 'utf8')
  assert.doesNotMatch(css, /\.module-node-head:has\(\.module-node-progress\)/)
  assert.doesNotMatch(css, /\.module-node-title:has\(\.module-node-progress\)/)
  assert.match(css, /\.module-node-type:has\(\.module-node-progress\)\s*\{[^}]*display:\s*flex;/)
  assert.match(css, /\.module-node-progress\s*\{[^}]*margin-inline-start:\s*auto;/)
})
