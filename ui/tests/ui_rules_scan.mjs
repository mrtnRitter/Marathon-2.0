import { readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

/** @typedef {{ rule: 'G1'|'G2'|'G3'|'G4'|'G5'|'G6', path: string, line: number, snippet: string }} Finding */

/** Class tokens reserved for native controls other than buttons. */
export const non_button_classes = [
  'file-browser-crumb',
  'file-browser-sort',
  'file-browser-source',
  'file-browser-view-option',
  'form-section-toggle',
  'list-name',
  'login-link',
  'module-node-lock',
  'module-node-progress',
  'module-output-toggle',
  'module-palette-category',
  'modules-list-item',
  'modules-preset-link',
  'share-dialog-level',
  'sidebar-bug',
  'sidebar-sign-out',
  'sidebar-toggle',
  'status-tab',
  'tab',
  'users-session-toggle',
]

const rules = ['G1', 'G2', 'G3', 'G4', 'G5', 'G6']
const number = String.raw`[+-]?(?:\d*\.\d+|\d+)(?:e[+-]?\d+)?`
const lengths = new RegExp(String.raw`(?<![\w.#-])(${number})(px|rem|em)(?![\w-])`, 'gi')
const numeric = new RegExp(`^${number}$`, 'i')
const js_digits = String.raw`\d(?:_?\d)*`
const js_number = new RegExp(String.raw`^[+-]?(?:0x[a-f\d](?:_?[a-f\d])*|0b[01](?:_?[01])*|0o[0-7](?:_?[0-7])*|(?:${js_digits}(?:\.(?:${js_digits})?)?|\.${js_digits})(?:e[+-]?${js_digits})?)$`, 'i')
const opacity = new RegExp(`^(${number})(%)?(?:\\s*!\\s*important)?$`, 'i')
const disabled = /:disabled\b|\[\s*aria-disabled\b|\.disabled\b|-disabled|\.is-dimmed\b|\.read-only\b/i
const underline = /(?<![\w-])underline(?![\w-])/i
const named_colors = `
  aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood
  cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray
  darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen
  darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue
  firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew
  hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
  lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
  lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid
  mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
  mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise
  palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown
  salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan
  teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen
`.trim().split(/\s+/)
const color_literals = /(?<![\w#-])(?:#(?:[a-f\d]{8}|[a-f\d]{6}|[a-f\d]{4}|[a-f\d]{3})|(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)(?=\s*\())(?![\w-])/gi
const color_words = new RegExp(String.raw`(?<![\w#-])(?:${named_colors.join('|')})(?![\w-])`, 'gi')
const color_keys = new Set(['color', 'background', 'backgroundColor', 'borderColor', 'outlineColor', 'fill', 'stroke'])
const disabled_properties = new Set(['color', 'background', 'background-color', 'border-color', 'filter'])
const decoration_keys = new Set(['textDecoration', 'textDecorationLine'])
const css_strings = /"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'/g
const css_lexemes = new RegExp(`${css_strings.source}|/\\*[\\s\\S]*?\\*/`, 'g')
const svg_tags = new Set('svg path circle ellipse line polyline polygon rect g symbol use'.split(' '))
const icon_props = new Set(['size', 'width', 'height', 'strokeWidth'])
const flow_props = new Map([
  ['Background', new Set(['gap', 'size', 'offset', 'x', 'y'])],
  ['ReactFlow', new Set(['defaultViewport', 'viewport', 'nodeOrigin', 'translateExtent', 'nodeExtent', 'snapGrid'])],
  ['BaseEdge', new Set(['path', 'labelX', 'labelY', 'interactionWidth'])],
  ['Handle', new Set(['position'])],
])
const rewrite = '.tools/node/bin/node ui/tests/ui_rules_scan.mjs --write-baseline'
const root_dir = fileURLToPath(new URL('../../', import.meta.url))

const blank = text => text.replace(/[^\r\n]/g, ' ')
const compare = (left, right) => left < right ? -1 : left > right ? 1 : 0
const trim_start = text => text.length - text.trimStart().length

function _line_at(text) {
  const starts = [0, ...Array.from(text.matchAll(/\n/g), match => match.index + 1)]
  return offset => {
    let low = 0, high = starts.length
    while (low + 1 < high) {
      const middle = (low + high) >> 1
      if (starts[middle] <= offset) low = middle
      else high = middle
    }
    return low + 1
  }
}

function _css_rules(text) {
  const clean = text.replace(css_lexemes, part => part.startsWith('/*') ? blank(part) : part)
  const structure = clean.replace(css_strings, blank)
  const frames = [], found = []
  let start = 0, depth = 0
  for (const { 0: char, index } of structure.matchAll(/\\[\s\S]|[()[\]{};]/g)) {
    if (char === '(' || char === '[') depth++
    if (char === ')' || char === ']') depth--
    if (depth || !['{', '}', ';'].includes(char)) continue
    const piece = clean.slice(start, index)
    const at = start + trim_start(piece)
    start = index + 1
    if (char === '{') {
      const selector = piece.trim()
      const ancestors = frames.filter(frame => !frame.selector.startsWith('@')).map(frame => frame.selector)
      const frame = { selector, ancestors, declarations: [] }
      frames.push(frame)
      found.push(frame)
      continue
    }
    const declaration = /^([\w-]+)\s*:\s*([\s\S]*)$/.exec(piece.trim())
    if (declaration && frames.length) {
      const [, prop, value] = declaration
      frames.at(-1).declarations.push({ prop, value, at, value_at: at + declaration[0].length - value.length })
    }
    if (char === '}') frames.pop()
  }
  return found
}

/** Return CSS selector rules with their own declarations and 1-based property lines. */
export function parse_css_rules(text) {
  const line_at = _line_at(text)
  return _css_rules(text).filter(rule => !rule.selector.startsWith('@')).map(({ selector, declarations }) => ({
    selector, declarations: declarations.map(({ prop, value, at }) => ({ prop, value, line: line_at(at) })),
  }))
}

function _value_findings(text, at, emit, { geometry = false, in_string = false, allow_color_words = true } = {}) {
  const value = text.replace(/\burl\(\s*(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|(?:\\.|[^)])*)\)/gi, blank)
  if (!geometry) {
    for (const { 1: magnitude, 2: unit, index } of value.matchAll(lengths)) {
      const px = unit.toLowerCase() === 'px', size = Number(magnitude)
      if (size !== 0 && !(px && Math.abs(size) === 1)) emit('G1', at + index)
    }
  }
  for (const { index } of (in_string ? text : value).matchAll(color_literals)) emit('G2', at + index)
  if (allow_color_words) for (const { index } of value.matchAll(color_words)) emit('G2', at + index)
}

function _disabled_selector(selector) {
  const structural = selector.replace(css_strings, blank)
  const outside = []
  let start = 0, nesting = 0, attribute = false
  for (const { 0: token, index } of structural.matchAll(/\\[\s\S]|:not\(|[()[\]]/gi)) {
    if (token === '[') attribute = true
    if (token === ']') attribute = false
    if (attribute) continue
    if (token.toLowerCase() === ':not(') {
      if (!nesting) outside.push(structural.slice(start, index))
      nesting++
    } else if (nesting && token === '(') {
      nesting++
    } else if (nesting && token === ')' && --nesting === 0) {
      start = index + 1
    }
  }
  if (!nesting) outside.push(structural.slice(start))
  return outside.some(part => disabled.test(part))
}

function _scan_css(text, path, emit) {
  for (const { selector, ancestors, declarations } of _css_rules(text)) {
    const is_disabled = path !== 'ui/src/theme/global.css' && [selector, ...ancestors].some(_disabled_selector)
    for (const { prop, value, at, value_at } of declarations) {
      const property = prop.toLowerCase()
      const bare = value.replace(css_strings, blank)
      _value_findings(bare, value_at, emit)
      if (is_disabled && disabled_properties.has(property)) emit('G3', at)
      if (is_disabled && property === 'opacity') {
        const amount = opacity.exec(bare.trim())
        if (!amount || Number(amount[1]) !== (amount[2] ? 100 : 1)) emit('G3', at)
      }
      if ((property === 'text-decoration' || property === 'text-decoration-line') && underline.test(bare)) emit('G6', at)
    }
  }
}

function _ts_tokens(text) {
  const lexeme = new RegExp(String.raw`\s+|//[^\n]*|/\*[\s\S]*?\*/|${css_strings.source}|[\w$]+(?:-[\w$]+)*|=>|[^]`, 'gy')
  const regex = /\/(?:\\[^\r\n]|\[(?:\\[^\r\n]|[^\]\\\r\n])*\]|[^/\\[\r\n])+\/[a-z]*/iy
  const template_part = /(?:\\[^]|[^`\\$]|\$(?!\{))*(?:\$\{|`|$)/gy
  let at = 0
  function lex(in_template = false) {
    const tokens = []
    let braces = 0
    while (at < text.length) {
      lexeme.lastIndex = at
      const { 0: value } = lexeme.exec(text)
      const start = at
      at = lexeme.lastIndex
      if (/^(?:\s|\/\/|\/\*)/.test(value)) continue
      if (value === '}' && in_template && braces === 0) break
      if (value === '{') braces++
      if (value === '}') braces--
      const previous = tokens.at(-1)?.value ?? ''
      if (value === '/' && /^(?:|[=(:,!\[&|?;{]|=>|return|throw)$/.test(previous)) {
        regex.lastIndex = start
        if (regex.test(text)) {
          at = regex.lastIndex
          tokens.push({ value: text.slice(start, at), at: start, kind: 'regex' })
          continue
        }
      }
      if (value === '`') {
        const parts = [], groups = []
        while (at < text.length) {
          template_part.lastIndex = at
          const { 0: part } = template_part.exec(text)
          const opens = part.endsWith('${')
          parts.push({ value: part.slice(0, opens ? -2 : part.endsWith('`') ? -1 : undefined), at })
          at = template_part.lastIndex
          if (!opens) break
          groups.push(lex(true))
        }
        tokens.push({ value: text.slice(start, at), at: start, kind: 'string', parts, groups })
      } else if (value.length > 1 && /^["']/.test(value)) {
        tokens.push({ value, at: start, kind: 'string', parts: [{ value: value.slice(1, -1), at: start + 1 }], groups: [] })
      } else {
        tokens.push({ value, at: start })
      }
    }
    return tokens
  }
  return lex()
}

const delimiters = { '(': ')', '[': ']', '{': '}' }
function _closing(tokens, from) {
  const stack = [delimiters[tokens[from]?.value]]
  for (let index = from + 1; index < tokens.length; index++) {
    const value = tokens[index].value
    if (Object.hasOwn(delimiters, value)) stack.push(delimiters[value])
    else if (value === stack.at(-1)) stack.pop()
    if (!stack.length) return index
  }
  return -1
}

function _jsx_tag(tokens, start) {
  const name = /^[A-Za-z_$][\w$-]*$/
  if (!name.test(tokens[start + 1]?.value ?? '')) return null
  let index = start + 2, tag = tokens[start + 1].value
  while (tokens[index]?.value === '.' && name.test(tokens[index + 1]?.value ?? '')) {
    tag += `.${tokens[index + 1].value}`
    index += 2
  }
  const attrs = []
  while (index < tokens.length) {
    const attr = tokens[index++].value
    if (attr === '>' || attr === '/' && tokens[index]?.value === '>') return { tag, attrs }
    if (attr === '{' && tokens[index]?.value === '.') {
      const close = _closing(tokens, index - 1)
      if (close < 0) return null
      index = close + 1
      continue
    }
    if (!name.test(attr)) return null
    if (tokens[index]?.value !== '=') continue
    const first = ++index
    const last = tokens[first]?.value === '{' ? _closing(tokens, first) : tokens[first]?.kind === 'string' ? first : -1
    if (last < 0) return null
    attrs.push({ attr, first, last })
    index = last + 1
  }
  return null
}

function _unparen(tokens) {
  while (tokens[0]?.value === '(' && _closing(tokens, 0) === tokens.length - 1) tokens = tokens.slice(1, -1)
  return tokens
}

function _literal(tokens) {
  tokens = _unparen(tokens)
  if (tokens.length === 1 && tokens[0].kind === 'string' && !tokens[0].groups.length) return tokens[0]
  const value = tokens.map(token => token.value).join('')
  if (js_number.test(value)) return { value, at: tokens[0].at }
  return null
}

function* _top_tokens(tokens, start = 0) {
  for (let index = start; index < tokens.length; index++) {
    const token = tokens[index].value
    yield { token, index }
    const close = Object.hasOwn(delimiters, token) ? _closing(tokens, index) : -1
    if (close >= 0) index = close
  }
}

function _conditional_branches(tokens) {
  let first = -1, depth = 0
  for (const { token, index } of _top_tokens(tokens)) {
    if (token === '?' && !['.', '?'].includes(tokens[index + 1]?.value) && tokens[index - 1]?.value !== '?') {
      if (!depth) first = index
      depth++
    } else if (token === ':' && depth && --depth === 0) {
      return [tokens.slice(first + 1, index), tokens.slice(index + 1)]
    }
  }
}

function* _fixed_values(tokens) {
  tokens = _unparen(tokens)
  const literal = _literal(tokens)
  if (literal) {
    yield literal
    return
  }
  for (const branch of _conditional_branches(tokens) ?? []) yield* _fixed_values(branch)
}

function _scan_style(tokens, emit, word_values) {
  if (tokens[0]?.value !== '{' || _closing(tokens, 0) !== tokens.length - 1) return
  for (let start = 1; start < tokens.length - 1;) {
    let colon = -1, end = start
    while (end < tokens.length - 1 && tokens[end].value !== ',') {
      const value = tokens[end].value
      if (value === ':' && colon < 0) colon = end
      const close = Object.hasOwn(delimiters, value) ? _closing(tokens, end) : -1
      end = close < 0 ? end + 1 : close + 1
    }
    if (colon >= 0 && tokens[start].value !== '.') {
      const value = tokens.slice(colon + 1, end)
      for (const token of value) if (token.kind === 'string') word_values.add(token)
      for (const literal of _fixed_values(value)) emit('G5', literal.at)
    }
    start = end + 1
  }
}

function _imports(tokens, module_name) {
  const names = new Map()
  for (let from = 0; from < tokens.length; from++) {
    if (tokens[from].value !== 'from' || !module_name.test(tokens[from + 1]?.parts?.[0]?.value ?? '')) continue
    let start = from - 1
    while (start >= 0 && tokens[start].value !== 'import' && tokens[start].value !== 'from') start--
    if (tokens[start]?.value !== 'import') continue
    for (let index = start + 1; index < from; index++) {
      const name = tokens[index].value
      if (!/^[\w$]+$/.test(name) || name === 'type') continue
      const alias = tokens[index + 1]?.value === 'as' ? tokens[index + 2].value : name
      names.set(alias, name)
      if (alias !== name) index += 2
    }
  }
  return names
}

function _value_tokens(tokens, start) {
  const stops = [',', ';', '}', ']', ')', '>', 'const', 'let', 'return', 'export']
  for (const { token, index } of _top_tokens(tokens, start)) {
    if (stops.includes(token)) return tokens.slice(start, index)
  }
  return tokens.slice(start)
}

const button_class = /^button(?:-\S+)?$/
const _class_tokens = value => value.trim().split(/\s+/)

function _has_button_class(tokens) {
  return tokens.some(token => _class_tokens(token.parts?.map(part => part.value).join('x') ?? '').some(name => button_class.test(name))
    || token.groups?.some(_has_button_class))
}

function* _class_values(tokens) {
  tokens = _unparen(tokens)
  const [value] = tokens
  if (tokens.length === 1 && value.kind === 'string') {
    function* expand(index, prefix) {
      const text = prefix + value.parts[index].value
      if (index === value.groups.length) {
        yield text
        return
      }
      for (const part of _class_values(value.groups[index])) yield* expand(index + 1, text + part)
    }
    yield* expand(0, '')
    return
  }
  const branches = _conditional_branches(tokens)
  if (branches) {
    for (const branch of branches) yield* _class_values(branch)
  } else if (tokens.length === 4 && /^[\w$]+$/.test(tokens[0].value) && tokens[1].value === '&' && tokens[2].value === '&') {
    yield ''
    yield 'false'
    yield* _class_values(tokens.slice(3))
  } else {
    // An unknown interpolation must not create a known class boundary.
    yield '\0'
  }
}

function _is_non_button(tokens) {
  let count = 0
  for (const value of _class_values(tokens)) {
    // Keep the finding if there are too many template variations to check.
    if (++count > 64 || value.includes('\0')) return false
    const names = _class_tokens(value)
    if (names.some(name => button_class.test(name)) || !names.some(name => non_button_classes.includes(name))) return false
  }
  return true
}

function _scan_ts(text, path, emit) {
  const tokens = _ts_tokens(text)
  const icons = _imports(tokens, /^lucide-react$/)
  const local_icons = _imports(tokens, /(?:^|\/)Icon(?:\.tsx?)?$/)
  const flow = _imports(tokens, /^@xyflow\/react$/)
  function scan(group, skip_geometry = false, inherited_words = false) {
    const geometry = new Set(), svg_data = new Set(), word_values = new Set(), attributes = new Set()
    for (let index = 0; index < group.length; index++) {
      if (!path.endsWith('.tsx') || group[index].value !== '<') continue
      const opening = _jsx_tag(group, index)
      if (!opening) continue
      const { tag, attrs } = opening
      const is_svg = svg_tags.has(tag)
      const is_icon = is_svg || icons.has(tag) || local_icons.has(tag) || ['Icon', 'CatWhiskers'].includes(tag)
        || path === 'ui/src/components/Icon.tsx' && tag === 'Component'
      const flow_geometry = path.startsWith('ui/src/features/workflow-editor/') && flow_props.get(flow.get(tag))
      let button_link = false, non_button = false
      for (const { attr, first, last } of attrs) {
        attributes.add(group[first - 2])
        const wrapped = first !== last
        const value = group.slice(first + Number(wrapped), last + Number(!wrapped))
        if (is_svg && ['d', 'viewBox', 'points'].includes(attr)) {
          for (let pos = first; pos <= last; pos++) svg_data.add(pos)
        }
        if (flow_geometry && flow_geometry.has(attr)) for (let pos = first; pos <= last; pos++) geometry.add(pos)
        if (!skip_geometry && is_icon && !geometry.has(first) && icon_props.has(attr)) {
          const literal = _literal(value)
          if (literal && (literal.parts ? numeric.test(literal.parts[0].value.trim()) : js_number.test(literal.value))) emit('G1', literal.at)
        }
        if (['class', 'className'].includes(attr)) {
          if (tag === 'button') non_button = _is_non_button(value)
          if (['a', 'Link', 'NavLink'].includes(tag)) button_link ||= _has_button_class(value)
        }
        if (color_keys.has(attr)) for (const token of value) if (token.kind === 'string') word_values.add(token)
        if (decoration_keys.has(attr)) for (const token of value) {
          if (token.parts?.some(part => underline.test(part.value))) emit('G6', token.at)
        }
        if (attr === 'style' && wrapped) _scan_style(value, emit, word_values)
      }
      if ((button_link || tag === 'button' && !non_button) && path !== 'ui/src/components/Button.tsx') emit('G4', group[index].at)
    }
    for (let index = 0; index < group.length; index++) {
      const token = group[index]
      const key = token.parts?.[0]?.value ?? token.value
      if (attributes.has(token) || !color_keys.has(key) && !decoration_keys.has(key)) continue
      const computed = group[index + 1]?.value === ']' && group[index - 1]?.value === '['
      const assign = index + (computed ? 2 : 1)
      const operator = group[assign]?.value, previous = group[index - (computed ? 2 : 1)]?.value
      if (![':', '='].includes(operator)) continue
      if (color_keys.has(key)) {
        const is_key = operator === ':' && ['{', ',', ';'].includes(previous)
          || operator === '=' && (previous === '.' || computed && /^[\w$]+$/.test(previous ?? ''))
        if (!is_key) continue
        for (const value of _value_tokens(group, assign + 1)) if (value.kind === 'string') word_values.add(value)
      } else {
        for (const value of _value_tokens(group, assign + 1)) {
          if (value.parts?.some(part => underline.test(part.value))) emit('G6', value.at)
        }
      }
    }
    for (let index = 0; index < group.length; index++) {
      const token = group[index]
      if (token.kind !== 'string') continue
      const is_geometry = skip_geometry || geometry.has(index) || svg_data.has(index)
      const allow_color_words = inherited_words || word_values.has(token)
      for (const part of token.parts) _value_findings(part.value, part.at, emit, { geometry: is_geometry, in_string: true, allow_color_words })
      for (const expression of token.groups) scan(expression, is_geometry, allow_color_words)
    }
  }
  scan(tokens)
}

function* _source_paths(dir, prefix = 'ui/src') {
  for (const entry of readdirSync(dir, { withFileTypes: true }).sort((left, right) => compare(left.name, right.name))) {
    const path = `${prefix}/${entry.name}`
    if (entry.isDirectory()) yield* _source_paths(join(dir, entry.name), path)
    else if (entry.isFile() && /\.(css|tsx?)$/.test(entry.name) && path !== 'ui/src/theme/tokens.css') yield path
  }
}

/** Scan UI sources under a repository root, retaining every occurrence. @param {string} root_dir @returns {Finding[]} */
export function scan_ui(root_dir) {
  const findings = []
  for (const path of _source_paths(join(root_dir, 'ui', 'src'))) {
    const text = readFileSync(join(root_dir, path), 'utf8')
    const lines = text.split('\n'), line_at = _line_at(text)
    const emit = (rule, at) => {
      const line = line_at(at)
      findings.push({ rule, path, line, snippet: lines[line - 1].trim() })
    }
    if (path.endsWith('.css')) _scan_css(text, path, emit)
    else _scan_ts(text, path, emit)
  }
  return findings.sort((left, right) => compare(left.path, right.path) || left.line - right.line || compare(left.rule, right.rule))
}

/** Return the line-independent identity of one finding. @param {Finding} finding @returns {string} */
export function baseline_key(finding) {
  return `${finding.rule}|${finding.path}|${finding.snippet}`
}

function _write_baseline(findings, allow_new) {
  const path = join(root_dir, 'ui/tests/ui_rules_baseline.json')
  const expected = new Map()
  if (!allow_new) {
    try {
      for (const { key, count } of JSON.parse(readFileSync(path, 'utf8'))) expected.set(key, count)
    } catch (error) {
      if (error.code !== 'ENOENT') throw error
    }
  }
  const counts = new Map(), added = []
  for (const finding of findings) {
    const key = baseline_key(finding), count = (counts.get(key) ?? 0) + 1
    counts.set(key, count)
    if (!allow_new && count > (expected.get(key) ?? 0)) added.push(finding)
  }
  if (added.length) {
    for (const { path, line, rule, snippet } of added) console.error(`${path}:${line} ${rule} Neue Abweichung: ${snippet}`)
    console.error('Bestandsliste unverändert. Neue Abweichungen beheben; --allow-new nur nach Freigabe durch CodeZilla.')
    process.exitCode = 1
    return
  }
  const baseline = [...counts].sort(([left], [right]) => compare(left, right)).map(([key, count]) => ({ key, count }))
  writeFileSync(path, `${JSON.stringify(baseline, null, 2)}\n`)
}

function _main(args) {
  const help = `Aufruf: ${rewrite.replace(' --write-baseline', ' [--write-baseline [--allow-new]]')}
--write-baseline: Bestandsliste nur kürzen.
--allow-new: neue Einträge nur nach Freigabe durch CodeZilla.`
  if (args.length === 1 && args[0] === '--help') {
    console.log(help)
    return
  }
  if (args.length && (args[0] !== '--write-baseline' || args.length > 2 || args.length === 2 && args[1] !== '--allow-new')) {
    console.error(help)
    process.exitCode = 1
    return
  }
  const findings = scan_ui(root_dir)
  if (args.length) {
    _write_baseline(findings, args[1] === '--allow-new')
    return
  }
  const by_rule = new Map(rules.map(rule => [rule, 0])), by_area = new Map()
  for (const { path, rule } of findings) {
    const [first, second] = path.slice('ui/src/'.length).split('/')
    const area = ['features', 'pages'].includes(first) && second ? `${first}/${second}` : first
    by_rule.set(rule, by_rule.get(rule) + 1)
    by_area.set(area, (by_area.get(area) ?? 0) + 1)
  }
  const format = pairs => pairs.map(([key, count]) => `${key}: ${count}`).join(', ')
  console.log(`Regeln: ${format([...by_rule])}\nBereiche: ${format([...by_area].sort(([left], [right]) => compare(left, right)))}\nGesamt: ${findings.length}`)
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) _main(process.argv.slice(2))
