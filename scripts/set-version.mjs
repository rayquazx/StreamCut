#!/usr/bin/env node
// Sets the app version everywhere it lives, before a release:
//   npm run set-version -- 2.0.0-beta.3
// package.json (root + app), engine/pyproject.toml (PEP 440: 2.0.0b3), engine/streamcut_engine/__init__.py,
// then package-lock.json and the API contract (shared/openapi.json carries the version).
import { execSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const version = process.argv[2]
if (!version || !/^\d+\.\d+\.\d+(-(alpha|beta|rc)\.\d+)?$/.test(version)) {
  console.error('usage: npm run set-version -- 2.0.0 | 2.0.1-beta.1')
  process.exit(1)
}

/** 2.0.0-beta.3 -> 2.0.0b3 (pyproject needs PEP 440). */
export function pep440(v) {
  return v.replace(/-alpha\./, 'a').replace(/-beta\./, 'b').replace(/-rc\./, 'rc')
}

const edit = (rel, fn) => {
  const file = join(root, rel)
  const before = readFileSync(file, 'utf8')
  const after = fn(before)
  if (after === before) throw new Error(`version not found in ${rel}`)
  writeFileSync(file, after)
  console.log('[version]', rel)
}

for (const rel of ['package.json', 'app/package.json']) edit(rel, (s) => s.replace(/("version":\s*")[^"]+(")/, `$1${version}$2`))
edit('engine/pyproject.toml', (s) => s.replace(/^(version\s*=\s*")[^"]+(")/m, `$1${pep440(version)}$2`))
edit('engine/streamcut_engine/__init__.py', (s) => s.replace(/(__version__\s*=\s*")[^"]+(")/, `$1${version}$2`))
execSync('npm install --package-lock-only --ignore-scripts', { cwd: root, stdio: 'inherit' })
execSync('npm run contract', { cwd: root, stdio: 'inherit' })
console.log(`[version] ${version} — next: npm run release (or npm run dist)`)
