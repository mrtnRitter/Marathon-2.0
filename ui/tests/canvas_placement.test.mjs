import assert from 'node:assert/strict'
import test from 'node:test'
import { centered_viewport, centering_target_id, create_centering_scheduler, default_module_size, insert_position, visible_area } from '../src/lib/canvas_placement.ts'

const center = { x: 200, y: 200 }
const candidate = { x: 80, y: 140, ...default_module_size }

test('insert_position centers a module when no rectangles are present', () => {
  assert.deepEqual(insert_position(center, []), { x: 80, y: 140 })
})

test('insert_position shifts down and right when the initial position overlaps', () => {
  assert.deepEqual(insert_position(center, [{ x: candidate.x, y: candidate.y, width: 30, height: 30 }]), { x: 110, y: 170 })
})

test('insert_position picks the first free position in an overlap chain', () => {
  assert.deepEqual(insert_position(center, [
    { x: candidate.x, y: candidate.y, width: 30, height: 30 },
    { x: 110, y: 170, width: 30, height: 30 },
  ]), { x: 140, y: 200 })
})

test('insert_position stops after twenty shifts', () => {
  const overlapping_rects = Array.from({ length: 21 }, () => ({ x: 0, y: 0, width: 2000, height: 2000 }))
  assert.deepEqual(insert_position(center, overlapping_rects), { x: 680, y: 740 })
})

test('insert_position does not treat touching edges as overlap', () => {
  assert.deepEqual(insert_position(center, [{ ...candidate, x: candidate.x + candidate.width }]), { x: 80, y: 140 })
})


test('centered_viewport centers a node and preserves zoom', () => {
  assert.deepEqual(
    centered_viewport({ x: 100, y: 50, width: 200, height: 100 }, 2, { width: 1000, height: 800 }),
    { x: 100, y: 200, zoom: 2 },
  )
})

test('centered_viewport handles zoom one', () => {
  assert.deepEqual(
    centered_viewport({ x: -50, y: 20, width: 100, height: 40 }, 1, { width: 400, height: 300 }),
    { x: 200, y: 110, zoom: 1 },
  )
})

test('centered_viewport handles a negative node position', () => {
  assert.deepEqual(
    centered_viewport({ x: -100, y: -50, width: 40, height: 20 }, 1.5, { width: 800, height: 600 }),
    { x: 520, y: 360, zoom: 1.5 },
  )
})


test('visible_area keeps the full canvas when there are no overlays', () => {
  assert.deepEqual(visible_area({ left: 100, top: 50, width: 1000, height: 800 }, []), { width: 1000, height: 800 })
})

test('visible_area shortens the canvas for a right-side overlay', () => {
  assert.deepEqual(visible_area(
    { left: 100, top: 50, width: 1000, height: 800 },
    [
      { left: 950, top: 100, width: 200, height: 400 },
      { left: 850, top: 100, width: 300, height: 400 },
    ],
  ), { width: 750, height: 800 })
})

test('visible_area ignores overlays outside the canvas bounds', () => {
  assert.deepEqual(visible_area(
    { left: 100, top: 50, width: 1000, height: 800 },
    [
      { left: 1200, top: 100, width: 200, height: 400 },
      { left: 800, top: 900, width: 200, height: 100 },
      { left: 80, top: 100, width: 200, height: 400 },
    ],
  ), { width: 1000, height: 800 })
})

test('visible_area clamps an overlay wider than the canvas to zero width', () => {
  assert.deepEqual(visible_area(
    { left: 100, top: 50, width: 1000, height: 800 },
    [{ left: 100, top: 50, width: 1200, height: 800 }],
  ), { width: 0, height: 800 })
})

function create_frame_clock() {
  let next_frame_id = 0
  const callbacks = new Map()
  const cancelled = new Set()
  return {
    request_frame(callback) {
      const frame_id = ++next_frame_id
      callbacks.set(frame_id, callback)
      return frame_id
    },
    cancel_frame(frame_id) { cancelled.add(frame_id) },
    was_cancelled(frame_id) { return cancelled.has(frame_id) },
    run_next() {
      const entry = [...callbacks].find(([frame_id]) => !cancelled.has(frame_id))
      assert.ok(entry, 'a pending frame exists')
      callbacks.delete(entry[0])
      entry[1]()
    },
    run_even_if_cancelled(frame_id) {
      const callback = callbacks.get(frame_id)
      assert.ok(callback, 'the callback remains available for a late-frame check')
      callbacks.delete(frame_id)
      callback()
    },
    next_pending_id() { return [...callbacks.keys()].find(frame_id => !cancelled.has(frame_id)) },
    pending_count() { return [...callbacks.keys()].filter(frame_id => !cancelled.has(frame_id)).length },
  }
}

test('centering_target_id selects edit settings and open monitor activity panels', () => {
  assert.equal(centering_target_id('edit', true, ['selected'], null), 'selected')
  assert.equal(centering_target_id('edit', true, [], 'locked'), 'locked')
  assert.equal(centering_target_id('edit', false, ['selected'], null), null)
  assert.equal(centering_target_id('monitor', false, ['selected'], null, 'selected'), 'selected')
  assert.equal(centering_target_id('monitor', false, ['selected'], null, null), null)
  assert.equal(centering_target_id('monitor', false, ['one', 'two'], null, 'one'), null)
})

test('reopening the same monitor activity panel centers the selected module again', () => {
  const frames = create_frame_clock()
  const calls = []
  const scheduler = create_centering_scheduler(module_id => calls.push(module_id), frames.request_frame, frames.cancel_frame)
  const target = activity_module_id => centering_target_id('monitor', false, ['selected'], null, activity_module_id)

  scheduler.set_target(target('selected'))
  frames.run_next()
  frames.run_next()
  assert.deepEqual(calls, ['selected'])

  scheduler.set_target(target(null))
  assert.equal(frames.pending_count(), 0)
  scheduler.set_target(target('selected'))
  assert.equal(frames.pending_count(), 1)
  frames.run_next()
  frames.run_next()
  assert.deepEqual(calls, ['selected', 'selected'])
  scheduler.dispose()
})

test('the second frame measures a panel rendered after the first frame', () => {
  const frames = create_frame_clock()
  const canvas = { getBoundingClientRect: () => ({ left: 100, top: 50, width: 1000, height: 800 }) }
  const calls = []
  let measured_panels = 0
  let rendered_panels = []
  const scheduler = create_centering_scheduler(() => {
    const bounds = canvas.getBoundingClientRect()
    const overlays = rendered_panels.map(panel => {
      const rect = panel.getBoundingClientRect()
      measured_panels++
      return { left: rect.left, top: rect.top, width: rect.width, height: rect.height }
    })
    calls.push(visible_area(bounds, overlays))
  }, frames.request_frame, frames.cancel_frame)
  scheduler.set_target('selected')
  assert.equal(measured_panels, 0)
  frames.run_next()
  rendered_panels = [{ getBoundingClientRect: () => ({ left: 700, top: 50, width: 400, height: 800 }) }]
  assert.equal(calls.length, 0)
  frames.run_next()
  assert.equal(measured_panels, 1)
  assert.deepEqual(calls, [{ width: 600, height: 800 }])
  scheduler.dispose()
})

test('unmount disposal cancels first and second animation frames', () => {
  for (const cancel_after_first of [false, true]) {
    const frames = create_frame_clock()
    const calls = []
    const scheduler = create_centering_scheduler(module_id => calls.push(module_id), frames.request_frame, frames.cancel_frame)
    scheduler.set_target('selected')
    if (cancel_after_first) frames.run_next()
    const pending_frame = frames.next_pending_id()

    scheduler.dispose()
    assert.equal(frames.was_cancelled(pending_frame), true)
    frames.run_even_if_cancelled(pending_frame)
    assert.deepEqual(calls, [])
    assert.equal(frames.pending_count(), 0)
  }
})

for (const mode of ['edit', 'monitor']) {
  test(`centering runs once per opened or switched module without changing zoom in ${mode}`, () => {
    const frames = create_frame_clock()
    const calls = []
    const zoom = 1.25
    const canvas = { left: 100, top: 50, width: 1000, height: 800 }
    const nodes = {
      first: { x: 100, y: 50, width: 200, height: 100 },
      second: { x: 400, y: 250, width: 80, height: 60 },
    }
    const set_viewport = (viewport, options) => calls.push({ viewport, options })
    const scheduler = create_centering_scheduler(module_id => {
      const viewport = centered_viewport(nodes[module_id], zoom, visible_area(canvas, []))
      set_viewport(viewport, { duration: 300 })
    }, frames.request_frame, frames.cancel_frame)

    const target = module_ids => centering_target_id(mode, mode === 'edit', module_ids, null, mode === 'monitor' ? module_ids[0] ?? null : null)
    scheduler.set_target(target(['first']))
    scheduler.set_target(target(['first']))
    assert.equal(frames.pending_count(), 1, 'same-module rerender does not schedule again')
    frames.run_next()
    assert.equal(calls.length, 0, 'centering waits for the second frame')
    frames.run_next()
    assert.deepEqual(calls, [{ viewport: { x: 250, y: 275, zoom: 1.25 }, options: { duration: 300 } }])

    scheduler.set_target(target(['first']))
    assert.equal(frames.pending_count(), 0, 'same-module rerender after centering stays idle')
    scheduler.set_target(target(['second']))
    frames.run_next()
    frames.run_next()
    assert.deepEqual(calls[1], { viewport: { x: -50, y: 50, zoom: 1.25 }, options: { duration: 300 } })
    scheduler.dispose()
  })

  test(`a module switch cancels a stale frame before centering the new target in ${mode}`, () => {
    const frames = create_frame_clock()
    const calls = []
    const scheduler = create_centering_scheduler(module_id => calls.push(module_id), frames.request_frame, frames.cancel_frame)
    const target = module_ids => centering_target_id(mode, mode === 'edit', module_ids, null, mode === 'monitor' ? module_ids[0] ?? null : null)
    scheduler.set_target(target(['first']))
    frames.run_next()
    const stale_second_frame = frames.next_pending_id()
    scheduler.set_target(target(['second']))
    frames.run_even_if_cancelled(stale_second_frame)
    assert.deepEqual(calls, [])
    frames.run_next()
    frames.run_next()
    assert.deepEqual(calls, ['second'])
    scheduler.dispose()
  })

  test(`a late old frame cannot affect cancellation for the new module in ${mode}`, () => {
    const frames = create_frame_clock()
    const calls = []
    const scheduler = create_centering_scheduler(module_id => calls.push(module_id), frames.request_frame, frames.cancel_frame)
    const target = module_ids => centering_target_id(mode, mode === 'edit', module_ids, null, mode === 'monitor' ? module_ids[0] ?? null : null)
    scheduler.set_target(target(['first']))
    const stale_first_frame = frames.next_pending_id()
    scheduler.set_target(target(['second']))
    const current_first_frame = frames.next_pending_id()
    frames.run_even_if_cancelled(stale_first_frame)
    scheduler.set_target(null)
    assert.equal(frames.was_cancelled(current_first_frame), true)
    frames.run_even_if_cancelled(current_first_frame)
    assert.deepEqual(calls, [])
    scheduler.dispose()
  })

  test(`closing before the second frame prevents late centering in ${mode}`, () => {
    const frames = create_frame_clock()
    const calls = []
    const scheduler = create_centering_scheduler(module_id => calls.push(module_id), frames.request_frame, frames.cancel_frame)
    scheduler.set_target('first')
    frames.run_next()
    const late_frame = frames.next_pending_id()
    scheduler.set_target(null)
    frames.run_even_if_cancelled(late_frame)
    assert.deepEqual(calls, [])
    scheduler.dispose()
  })
}
