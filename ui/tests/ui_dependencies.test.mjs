import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'

const test_dir = path.dirname(fileURLToPath(import.meta.url))
const repo_dir = path.resolve(test_dir, '../..')
const source_dir = path.join(repo_dir, 'ui', 'src')
const ui_package_path = path.join(repo_dir, 'ui', 'package.json')
const root_package_path = path.join(repo_dir, 'package.json')
const import_pattern = /\b(?:import\s+(?:type\s+)?(?:[^;'\"]*?\s+from\s*)?|export\s+(?:type\s+)?[^;'\"]*?\s+from\s*)(['\"])([^'\"]+)\1|\bimport\s*\(\s*(['\"])([^'\"]+)\3\s*\)/g

function source_files(directory) {
  return fs.readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const entry_path = path.join(directory, entry.name)
    if (entry.isDirectory()) return source_files(entry_path)
    return entry.isFile() && /\.tsx?$/.test(entry.name) ? [entry_path] : []
  }).sort()
}

function package_name(specifier) {
  const parts = specifier.split('/')
  return specifier.startsWith('@') ? parts.slice(0, 2).join('/') : parts[0]
}

function source_specifiers(source) {
  return [...source.matchAll(import_pattern)].map((match) => match[2] ?? match[4])
}

test('all UI source packages are declared in ui/package.json', () => {
  const ui_package = JSON.parse(fs.readFileSync(ui_package_path, 'utf8'))
  const declared = new Set([
    ...Object.keys(ui_package.dependencies ?? {}),
    ...Object.keys(ui_package.devDependencies ?? {}),
  ])
  const missing = new Map()

  for (const file_path of source_files(source_dir)) {
    const source = fs.readFileSync(file_path, 'utf8')
    for (const raw_specifier of source_specifiers(source)) {
      const specifier = raw_specifier.split('?')[0]
      if (!specifier || specifier.startsWith('.') || specifier.startsWith('/') || specifier.startsWith('node:')) continue
      const name = package_name(specifier)
      if (!declared.has(name) && !missing.has(name)) {
        missing.set(name, path.relative(repo_dir, file_path).split(path.sep).join('/'))
      }
    }
  }

  const details = [...missing].map(([name, file_path]) => `${name} (z. B. ${file_path})`).join('; ')
  assert.equal(missing.size, 0, `Nicht in ui/package.json: ${details}`)
})

test('UI dependencies are not declared in the repository root', () => {
  assert.equal(
    fs.existsSync(root_package_path),
    false,
    'package.json im Hauptordner: UI-Pakete gehören nach ui/package.json',
  )
})
