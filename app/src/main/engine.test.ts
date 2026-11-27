// @vitest-environment node
// Integration test: supervises the real Python engine from engine/.venv.
import { existsSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import type { EngineStatus } from '../preload/api'
import { EngineProcess } from './engine'
import { pythonIn } from './runtime'

const engineDir = resolve(import.meta.dirname, '../../../engine')
const pythonPath = pythonIn(join(engineDir, '.venv'), true)
const logDir = mkdtempSync(join(tmpdir(), 'streamcut-test-'))

describe('EngineProcess', () => {
  it.skipIf(!existsSync(pythonPath))('starts, serves /health, and stops cleanly', async () => {
    const states: EngineStatus['state'][] = []
    const engine = new EngineProcess({ engineDir, pythonPath, logDir, onStatus: (s) => states.push(s.state) })
    await engine.start()

    const status = engine.getStatus()
    expect(status.state).toBe('running')
    expect(status.url).toMatch(/^http:\/\/127\.0\.0\.1:\d+$/)

    // Token is required.
    expect((await fetch(`${status.url}/health`)).status).toBe(401)
    const ok = await fetch(`${status.url}/health`, { headers: { 'X-Engine-Token': status.token! } })
    expect(ok.status).toBe(200)

    await engine.stop()
    expect(engine.getStatus().state).toBe('stopped')
    expect(states).toEqual(['starting', 'running', 'stopped'])
    await expect(fetch(`${status.url}/health`)).rejects.toThrow()
  }, 30_000)

  it('reports python_missing without retry loops', async () => {
    const engine = new EngineProcess({ engineDir, pythonPath: join(logDir, 'nope', 'python'), logDir })
    await engine.start()
    expect(engine.getStatus()).toMatchObject({ state: 'crashed', errorCode: 'python_missing' })
  })
})
