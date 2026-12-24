import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { parse_css_rules } from './ui_rules_scan.mjs'

const component = name => readFileSync(new URL(`../src/components/${name}`, import.meta.url), 'utf8')

function declarations(rules, selector) {
  const rule = rules.find(rule => rule.selector.split(/,(?![^()]*\))/).map(part => part.trim()).includes(selector))
  assert.ok(rule, `Missing selector: ${selector}`)
  return Object.fromEntries(rule.declarations.map(({ prop, value }) => [prop, value]))
}

test('IconSize uses a class without forwarding size or strokeWidth', () => {
  const source = component('Icon.tsx')
  assert.match(source, /export type IconSize = 'sm' \| 'md' \| 'lg'/)
  assert.match(source, /size = 'sm'.*size\?: IconSize \| number/)
  assert.match(source, /typeof size === 'number'\s*\?\s*\{\s*size,\s*strokeWidth: 1\.75\s*\}\s*:\s*\{\s*className: `icon icon-\$\{size\}`\s*\}/)
  assert.match(source, /<Component \{\.\.\.icon_props\}/)
  assert.match(source, /<CatWhiskers \{\.\.\.icon_props\}/)
  assert.match(source, /<svg className=\{className\} width=\{size\} height=\{size\}[^\n]*strokeWidth=\{strokeWidth\}/)
  assert.match(source, /class_name[^\n]*'text-error'/)
  for (const [name, symbol] of [['stop-red', 'Square'], ['jobs-cancel-red', 'X'], ['delete-forever', 'Trash2']]) {
    assert.match(source, new RegExp(`(?:'${name}'|${name}): ${symbol}\\b`))
  }
  assert.match(source, /<Component[^\n]*className=\{class_name\}/)
})

for (const [name, symbol] of [
  ['shield-check', 'ShieldCheck'],
  ['archive', 'Archive'],
  ['archive-restore', 'ArchiveRestore'],
  ['external-link', 'ExternalLink'],
]) {
  test(`${name} uses ${symbol} rather than the fallback icon`, () => {
    assert.match(component('Icon.tsx'), new RegExp(`(?:^|[,{]\\s*)(?:'${name}'|${name}): ${symbol}\\b`, 'm'))
  })
}

test('share levels use users-plus and the requested mixed icon', () => {
  const source = component('Icon.tsx')
  const dialog = component('ShareDialog.tsx')
  assert.match(source, /function UsersPlus\(/)
  assert.match(source, /if \(name === 'users-plus'\) return <UsersPlus/)
  assert.match(source, /<path d="M20\.5 17\.5v5"/)
  assert.match(source, /<path d="M18 20h5"/)
  assert.doesNotMatch(source, /Forward|forward/)
  assert.match(dialog, /reshare: 'users-plus'/)
  assert.match(source, /(?:'circle-dashed'|circle-dashed): CircleDashed\b/)
})

function sample_segment(start, end, max_step = 0.02) {
  const length = Math.hypot(end.x - start.x, end.y - start.y)
  const steps = Math.max(1, Math.ceil(length / max_step))
  return Array.from({ length: steps + 1 }, (_, index) => {
    const ratio = index / steps
    return { x: start.x + (end.x - start.x) * ratio, y: start.y + (end.y - start.y) * ratio }
  })
}

function sample_arc(start, args, relative, max_step) {
  let [rx, ry, rotation, large_arc, sweep, end_x, end_y] = args
  const end = relative ? { x: start.x + end_x, y: start.y + end_y } : { x: end_x, y: end_y }
  rx = Math.abs(rx)
  ry = Math.abs(ry)
  if (!rx || !ry || (start.x === end.x && start.y === end.y)) return sample_segment(start, end, max_step)

  const phi = rotation * Math.PI / 180
  const cos_phi = Math.cos(phi)
  const sin_phi = Math.sin(phi)
  const half_dx = (start.x - end.x) / 2
  const half_dy = (start.y - end.y) / 2
  const x_prime = cos_phi * half_dx + sin_phi * half_dy
  const y_prime = -sin_phi * half_dx + cos_phi * half_dy
  const scale = x_prime ** 2 / rx ** 2 + y_prime ** 2 / ry ** 2
  if (scale > 1) {
    rx *= Math.sqrt(scale)
    ry *= Math.sqrt(scale)
  }

  const numerator = Math.max(0, rx ** 2 * ry ** 2 - rx ** 2 * y_prime ** 2 - ry ** 2 * x_prime ** 2)
  const denominator = rx ** 2 * y_prime ** 2 + ry ** 2 * x_prime ** 2
  const sign = large_arc === sweep ? -1 : 1
  const factor = denominator ? sign * Math.sqrt(numerator / denominator) : 0
  const center_x_prime = factor * rx * y_prime / ry
  const center_y_prime = -factor * ry * x_prime / rx
  const center = {
    x: cos_phi * center_x_prime - sin_phi * center_y_prime + (start.x + end.x) / 2,
    y: sin_phi * center_x_prime + cos_phi * center_y_prime + (start.y + end.y) / 2,
  }
  const start_vector = { x: (x_prime - center_x_prime) / rx, y: (y_prime - center_y_prime) / ry }
  const end_vector = { x: (-x_prime - center_x_prime) / rx, y: (-y_prime - center_y_prime) / ry }
  const angle = Math.atan2(start_vector.x * end_vector.y - start_vector.y * end_vector.x,
    start_vector.x * end_vector.x + start_vector.y * end_vector.y)
  let delta = angle
  if (!sweep && delta > 0) delta -= 2 * Math.PI
  if (sweep && delta < 0) delta += 2 * Math.PI
  const steps = Math.max(1, Math.ceil(Math.max(rx, ry) * Math.abs(delta) / max_step))
  return Array.from({ length: steps + 1 }, (_, index) => {
    const theta = Math.atan2(start_vector.y, start_vector.x) + delta * index / steps
    const x = rx * Math.cos(theta)
    const y = ry * Math.sin(theta)
    return {
      x: center.x + cos_phi * x - sin_phi * y,
      y: center.y + sin_phi * x + cos_phi * y,
    }
  })
}

function sample_svg_path(data, max_step = 0.02) {
  const tokens = data.match(/[a-zA-Z]|-?(?:\d+\.?\d*|\.\d+)/g) ?? []
  const points = []
  let current = { x: 0, y: 0 }
  let command = ''
  let index = 0
  while (index < tokens.length) {
    if (/^[a-zA-Z]$/.test(tokens[index])) command = tokens[index++]
    const start = current
    let end
    if (command === 'M') {
      end = { x: Number(tokens[index++]), y: Number(tokens[index++]) }
      points.push(end)
    } else if (command === 'H' || command === 'h') {
      const x = Number(tokens[index++])
      end = { x: command === 'h' ? current.x + x : x, y: current.y }
      points.push(...sample_segment(start, end, max_step).slice(1))
    } else if (command === 'V' || command === 'v') {
      const y = Number(tokens[index++])
      end = { x: current.x, y: command === 'v' ? current.y + y : y }
      points.push(...sample_segment(start, end, max_step).slice(1))
    } else if (command === 'A' || command === 'a') {
      const args = tokens.slice(index, index + 7).map(Number)
      assert.equal(args.length, 7, `Incomplete SVG arc: ${data}`)
      index += 7
      const arc_points = sample_arc(start, args, command === 'a', max_step)
      end = arc_points.at(-1)
      points.push(...arc_points.slice(1))
    } else {
      assert.fail(`Unexpected SVG path command: ${command}`)
    }
    current = end
  }
  return points
}

test('users-plus keeps a visible gap around the plus', () => {
  const source = component('Icon.tsx')
  const users_plus = source.slice(source.indexOf('function UsersPlus'), source.indexOf('/** Renders'))
  const path_data = [...users_plus.matchAll(/<path d="([^"]+)" \/>/g)].map(([, data]) => data)
  const plus_paths = path_data.filter(path => /^M(?:20\.5 17\.5|18 20)/.test(path))
  const person_paths = path_data.filter(path => !plus_paths.includes(path))
  assert.equal(plus_paths.length, 2)
  assert.ok(person_paths.length >= 3, 'All person paths must be included')

  const person_points = person_paths.flatMap(path => sample_svg_path(path))
  const circles = [...users_plus.matchAll(/<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)" \/>/g)]
  assert.ok(circles.length > 0, 'Person head circles must be included')
  for (const [, cx, cy, radius] of circles) {
    const count = Math.ceil(2 * Math.PI * Number(radius) / 0.02)
    for (let step = 0; step < count; step++) {
      const angle = 2 * Math.PI * step / count
      person_points.push({ x: Number(cx) + Number(radius) * Math.cos(angle), y: Number(cy) + Number(radius) * Math.sin(angle) })
    }
  }

  const plus_segments = plus_paths.map(path => {
    const points = sample_svg_path(path)
    return [points[0], points.at(-1)]
  })
  assert.equal(plus_segments.length, 2)
  for (const [start, end] of plus_segments) {
    const arm_length = Math.hypot(end.x - start.x, end.y - start.y)
    assert.ok(arm_length >= 5, `Plus arm is too short: ${arm_length}`)
    assert.ok(arm_length * 14 / 24 >= 2.5, 'Plus arm must remain recognizable at sm (14px)')
    for (const plus_point of sample_segment(start, end)) {
      for (const person_point of person_points) {
        assert.ok(Math.hypot(plus_point.x - person_point.x, plus_point.y - person_point.y) >= 2.77,
          `Plus/person spacing is below 2.75 at (${plus_point.x}, ${plus_point.y}) and (${person_point.x}, ${person_point.y})`)
      }
    }
  }
})

test('reprocess and restore use different icons', () => {
  const source = component('Icon.tsx')
  assert.match(source, /\breprocess: RefreshCw\b/)
  assert.match(source, /\brestore: RotateCcw\b/)
})

test('Icon.css sets dimensions and stroke from the icon tokens', () => {
  const rules = parse_css_rules(component('Icon.css'))
  assert.equal(declarations(rules, '.icon')['stroke-width'], 'var(--icon-stroke)')
  for (const size of ['sm', 'md', 'lg']) {
    const rule = declarations(rules, `.icon-${size}`)
    assert.equal(rule.width, `var(--icon-${size})`)
    assert.equal(rule.height, `var(--icon-${size})`)
  }
})

test('only unfilled icon-only buttons are frameless, including on enabled hover', () => {
  const rules = parse_css_rules(component('Button.css'))
  const selector = '.button.button-icon-only:not(.button-primary, .danger)'
  assert.deepEqual(declarations(rules, selector), {
    background: 'transparent', 'border-color': 'transparent', color: 'var(--text-muted)',
  })
  assert.deepEqual(declarations(rules, `${selector}:hover:not(:disabled):not([aria-disabled="true"])`), {
    background: 'var(--bg-hover)', 'border-color': 'transparent', color: 'var(--text)',
  })
  assert.equal(declarations(rules, '.button-danger-symbol svg').color, 'var(--status-failed)')
  assert.equal(declarations(rules, '.button-primary').background, 'var(--accent)')
  assert.equal(declarations(rules, '.button.danger').background, 'var(--status-failed)')
})

test('button SVG dimensions override the icon class with a more specific selector', () => {
  const rules = parse_css_rules(component('Button.css'))
  const svg = declarations(rules, '.button svg')
  assert.equal(svg.width, 'var(--button-icon-size)')
  assert.equal(svg.height, 'var(--button-icon-size)')
  assert.equal(declarations(rules, '.button')['--button-icon-size'], 'var(--icon-sm)')
  assert.equal(declarations(rules, '.button-lg')['--button-icon-size'], 'var(--icon-md)')
})
