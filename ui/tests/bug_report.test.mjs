import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { transformSync } from 'rolldown/utils'
import { bug_report_questions, can_send_bug_report } from '../src/lib/bug_report.ts'

const jsx = (type, props) => ({ type, props })
class TestApiError extends Error { constructor(detail) { super(detail); this.detail = detail } }

function load_component(path, name, dependencies) {
  const source = transformSync(path, readFileSync(new URL(path, import.meta.url), 'utf8'), { jsx: { runtime: 'automatic' } }).code
    .replace(/export function /g, 'function ')
    .replace(/^import ["'][^"']+\.css["'];$/gm, '')
    .replace(/import \{([^}]+)\} from ["']([^"']+)["'];/g, (_, members, dependency) =>
      `const {${members.replace(/\s+as\s+/g, ': ')}} = require(${JSON.stringify(dependency)});`)
  return new Function('require', `${source}\nreturn ${name}`)(dependency => {
    if (dependency === 'react/jsx-runtime') return { Fragment: 'Fragment', jsx, jsxs: jsx }
    const key = dependency.split('/').at(-1)
    return dependencies[key] ?? { [key]: key }
  })
}

function bug_report_fixture(api = {}) {
  const hooks = []
  let cursor = 0
  const notices = []
  const defaults = {
    get_bug_report_status: async () => ({ available: true, detail: null }),
    send_bug_report: async () => ({ detail: 'Bug-Report gesendet' }),
  }
  const panel = load_component('../src/components/BugReportPanel.tsx', 'BugReportPanel', {
    react: {
      useRef(initial) {
        const index = cursor++
        if (!(index in hooks)) hooks[index] = { current: initial }
        return hooks[index]
      },
      useState(initial) {
        const index = cursor++
        if (!(index in hooks)) hooks[index] = initial
        return [hooks[index], next => { hooks[index] = typeof next === 'function' ? next(hooks[index]) : next }]
      },
      useEffect(effect, dependencies) {
        const index = cursor++
        const previous = hooks[index]
        if (previous && dependencies.every((value, item) => value === previous.dependencies[item])) return
        previous?.cleanup?.()
        hooks[index] = { dependencies, cleanup: effect() }
      },
    },
    api: { ApiError: TestApiError, ...defaults, ...api },
    Toast: { notify: message => notices.push(message) },
    bug_report: { bug_report_questions, can_send_bug_report },
  })
  return {
    notices,
    closed: 0,
    render(open) { cursor = 0; return panel({ open, on_close: () => { this.closed++ } }) },
  }
}

const status_available = { available: true, detail: null }
const valid_input = { subject: 'Fehler', goal: '', expected: '', actual: 'Unerwartetes Ergebnis' }
const flush = async () => { await new Promise(resolve => setImmediate(resolve)); await Promise.resolve() }
const panel_children = tree => tree.props.children.flat().filter(child => child?.props)
const panel_nodes = tree => {
  const visit = node => Array.isArray(node) ? node.flatMap(visit) : node?.props ? [node, ...visit(node.props.children)] : []
  return visit(tree.props.children)
}
const get_action = (tree, label) => tree.props.actions.find(action => action.label === label)
const get_alert = tree => panel_nodes(tree).find(node => node.props.role === 'alert')

const auto_textarea = load_component('../src/components/AutoTextarea.tsx', 'AutoTextarea', {
  react: { useRef: () => ({ current: null }), useLayoutEffect() {} },
})

test('AutoTextarea behält die bestehende Standardhöhe und erlaubt größere Felder', () => {
  assert.equal(auto_textarea({ value: '', on_change() {} }).props.rows, 1)
  assert.equal(auto_textarea({ value: '', on_change() {}, rows: 5 }).props.rows, 5)
})

function set_input(tree, field, value) {
  const node = panel_nodes(tree).find(child => child.type === 'input' && child.props.id === `field-${field}`)
  node.props.onChange({ target: { value } })
}

function set_answer(tree, field, value) {
  const node = panel_nodes(tree).find(child => child.type === 'AutoTextarea' && child.props.id === `field-${field}`)
  node.props.on_change(value)
}

const pending = () => {
  let resolve
  let reject
  const promise = new Promise((accept, fail) => { resolve = accept; reject = fail })
  return { promise, resolve, reject }
}

test('can_send_bug_report verlangt Betreff, Antwort und keinen Versand; unbekannter Status bleibt erlaubt', () => {
  assert.deepEqual(bug_report_questions, [
    { key: 'goal', label: 'Was wolltest Du machen?' },
    { key: 'expected', label: 'Was hast Du erwartet?' },
    { key: 'actual', label: 'Was ist passiert?' },
  ])
  assert.equal(can_send_bug_report({ ...valid_input, subject: '  ' }, status_available, false), false)
  assert.equal(can_send_bug_report({ ...valid_input, actual: ' \n ' }, status_available, false), false)
  assert.equal(can_send_bug_report(valid_input, status_available, false), true)
  assert.equal(can_send_bug_report(valid_input, null, false), true)
  assert.equal(can_send_bug_report(valid_input, { available: false, detail: 'Nicht verfügbar' }, false), false)
  assert.equal(can_send_bug_report(valid_input, status_available, true), false)
})

test('nicht verfügbarer Versand zeigt roten Hinweis und sperrt Senden', async () => {
  const fixture = bug_report_fixture({ async get_bug_report_status() { return { available: false, detail: 'Mailversand nicht eingerichtet' } } })
  fixture.render(true)
  await flush()
  const tree = fixture.render(true)
  assert.equal(get_alert(tree)?.props.children, 'Mailversand nicht eingerichtet')
  assert.equal(get_action(tree, 'Senden').disabled, true)
  const fields = panel_nodes(tree).filter(node => node.type === 'input' || node.type === 'AutoTextarea')
  assert.deepEqual(fields.map(node => node.props.id), ['field-bug_subject', 'field-goal', 'field-expected', 'field-actual'])
  assert.deepEqual(fields.filter(node => node.type === 'AutoTextarea').map(node => node.props.rows), [5, 5, 5])
})

test('fehlgeschlagene Statusabfrage lässt gültiges Formular sendbar', async () => {
  const fixture = bug_report_fixture({ async get_bug_report_status() { throw new Error('offline') } })
  fixture.render(true)
  let tree = fixture.render(true)
  set_input(tree, 'bug_subject', valid_input.subject)
  set_answer(tree, 'goal', valid_input.goal)
  set_answer(tree, 'expected', valid_input.expected)
  set_answer(tree, 'actual', valid_input.actual)
  tree = fixture.render(true)
  await flush()
  tree = fixture.render(true)
  assert.equal(get_alert(tree), undefined)
  assert.equal(get_action(tree, 'Senden').disabled, false)
})

test('Fehler beim Senden behält alle Eingaben und zeigt die Fehlermeldung', async () => {
  const fixture = bug_report_fixture({ async send_bug_report() { throw Object.assign(new Error('Mail fehlgeschlagen'), { detail: 'Mail fehlgeschlagen' }) } })
  fixture.render(true)
  await flush()
  let tree = fixture.render(true)
  set_input(tree, 'bug_subject', valid_input.subject)
  set_answer(tree, 'goal', 'Video schneiden')
  set_answer(tree, 'expected', 'Export fertig')
  set_answer(tree, 'actual', 'Export fehlt')
  tree = fixture.render(true)
  get_action(tree, 'Senden').on_click()
  await flush()
  tree = fixture.render(true)
  assert.equal(get_alert(tree)?.props.children, 'Mail fehlgeschlagen')
  assert.equal(get_action(tree, 'Senden').disabled, false)
  assert.equal(panel_nodes(tree).find(node => node.type === 'input').props.value, valid_input.subject)
  assert.deepEqual(panel_nodes(tree).filter(node => node.type === 'AutoTextarea').map(node => node.props.value), ['Video schneiden', 'Export fertig', 'Export fehlt'])
})

test('Schließen blockiert nicht auf einen nie beantworteten Versand', async () => {
  const sending = pending()
  const fixture = bug_report_fixture({ send_bug_report: () => sending.promise })
  fixture.render(true)
  await flush()
  let tree = fixture.render(true)
  set_input(tree, 'bug_subject', valid_input.subject)
  set_answer(tree, 'actual', valid_input.actual)
  tree = fixture.render(true)
  get_action(tree, 'Senden').on_click()
  tree = fixture.render(true)
  assert.equal(panel_nodes(tree).find(node => node.type === 'input').props.disabled, true)
  assert.equal(panel_nodes(tree).filter(node => node.type === 'AutoTextarea').every(node => node.props.disabled), true)
  assert.equal(get_action(tree, 'Senden').disabled, true)
  assert.equal(get_action(tree, 'Abbrechen').disabled, undefined)
  fixture.render(false)
  tree = fixture.render(true)
  assert.equal(panel_nodes(tree).find(node => node.type === 'input').props.value, '')
  assert.deepEqual(panel_nodes(tree).filter(node => node.type === 'AutoTextarea').map(node => node.props.value), ['', '', ''])
  assert.equal(get_action(tree, 'Senden').disabled, true)
  sending.resolve({ detail: 'Zu spät' })
  await flush()
})

test('verspäteter Erfolg schließt oder verändert kein neu geöffnetes Formular', async () => {
  const sending = pending()
  const fixture = bug_report_fixture({ send_bug_report: () => sending.promise })
  fixture.render(true)
  await flush()
  let tree = fixture.render(true)
  set_input(tree, 'bug_subject', valid_input.subject)
  set_answer(tree, 'actual', valid_input.actual)
  tree = fixture.render(true)
  get_action(tree, 'Senden').on_click()
  fixture.render(false)
  tree = fixture.render(true)
  sending.resolve({ detail: 'Erfolgreich versendet' })
  await flush()
  tree = fixture.render(true)
  assert.equal(fixture.notices.at(-1), 'Erfolgreich versendet')
  assert.equal(fixture.closed, 0)
  assert.equal(tree.props.open, true)
  assert.equal(panel_nodes(tree).find(node => node.type === 'input').props.value, '')
  assert.deepEqual(panel_nodes(tree).filter(node => node.type === 'AutoTextarea').map(node => node.props.value), ['', '', ''])
})

test('verspäteter alter Versand verändert keinen inzwischen laufenden neuen Versand', async () => {
  const old_send = pending()
  const new_send = pending()
  let send_index = 0
  const fixture = bug_report_fixture({ send_bug_report: () => [old_send, new_send][send_index++].promise })
  fixture.render(true)
  await flush()
  let tree = fixture.render(true)
  set_input(tree, 'bug_subject', 'Alter Report')
  set_answer(tree, 'actual', 'Alter Fehler')
  tree = fixture.render(true)
  get_action(tree, 'Senden').on_click()

  fixture.render(false)
  fixture.render(true)
  await flush()
  tree = fixture.render(true)
  set_input(tree, 'bug_subject', 'Neuer Report')
  set_answer(tree, 'actual', 'Neuer Fehler')
  tree = fixture.render(true)
  get_action(tree, 'Senden').on_click()
  tree = fixture.render(true)
  assert.equal(panel_nodes(tree).find(node => node.type === 'input').props.disabled, true)

  old_send.resolve({ detail: 'Alter Report gesendet' })
  await flush()
  tree = fixture.render(true)
  assert.equal(tree.props.open, true)
  assert.equal(fixture.closed, 0)
  assert.equal(panel_nodes(tree).find(node => node.type === 'input').props.value, 'Neuer Report')
  assert.equal(panel_nodes(tree).find(node => node.type === 'input').props.disabled, true)
  assert.equal(get_action(tree, 'Senden').disabled, true)
  assert.deepEqual(fixture.notices, ['Alter Report gesendet'])

  new_send.resolve({ detail: 'Neuer Report gesendet' })
  await flush()
  assert.equal(fixture.closed, 1)
  assert.deepEqual(fixture.notices, ['Alter Report gesendet', 'Neuer Report gesendet'])
})

test('verspäteter Fehler meldet sich nur per Hinweis und lässt neues Formular offen', async () => {
  const sending = pending()
  const fixture = bug_report_fixture({ send_bug_report: () => sending.promise })
  fixture.render(true)
  await flush()
  let tree = fixture.render(true)
  set_input(tree, 'bug_subject', valid_input.subject)
  set_answer(tree, 'actual', valid_input.actual)
  tree = fixture.render(true)
  get_action(tree, 'Senden').on_click()
  fixture.render(false)
  tree = fixture.render(true)
  sending.reject(Object.assign(new Error('Später Fehler'), { detail: 'Später Fehler' }))
  await flush()
  tree = fixture.render(true)
  assert.equal(fixture.notices.at(-1), 'Später Fehler')
  assert.equal(fixture.closed, 0)
  assert.equal(tree.props.open, true)
  assert.equal(panel_nodes(tree).find(node => node.type === 'input').props.value, '')
  assert.equal(get_alert(tree), undefined)
})

test('Statusabfrage wird beim Schließen abgebrochen', () => {
  let signal
  const fixture = bug_report_fixture({ get_bug_report_status(_signal) { signal = _signal; return new Promise(() => {}) } })
  fixture.render(true)
  assert.equal(signal?.aborted, false)
  fixture.render(false)
  assert.equal(signal?.aborted, true)
})


test('Erfolg im aktuellen Lauf meldet sich und schließt das Panel', async () => {
  const fixture = bug_report_fixture()
  fixture.render(true)
  await flush()
  let tree = fixture.render(true)
  set_input(tree, 'bug_subject', valid_input.subject)
  set_answer(tree, 'actual', valid_input.actual)
  tree = fixture.render(true)
  get_action(tree, 'Senden').on_click()
  await flush()
  assert.equal(fixture.notices.at(-1), 'Bug-Report gesendet')
  assert.equal(fixture.closed, 1)
})
