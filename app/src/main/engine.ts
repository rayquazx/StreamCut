// Spawns and supervises the Python engine process.
// - picks a free localhost port and a per-launch token (passed via env, not argv)
// - waits for /health, reports status changes
// - auto-restarts after a crash (limited), stops gracefully by closing stdin
import { spawn, type ChildProcess } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { existsSync } from 'node:fs'
import { createServer } from 'node:net'
import { ENGINE_TOKEN_HEADER, type HealthResponse } from '@streamcut/shared'
import type { EngineStatus } from '../preload/api'
import { engineEnv } from './runtime'

export interface EngineOptions {
  engineDir: string
  pythonPath: string
  logDir: string
  /** Extra environment (bundled ffmpeg / models in the installed app). */
  env?: Record<string, string>
  /** Bundled Python: drop PYTHONHOME/PYTHONPATH etc. inherited from the user's environment. */
  isolatePython?: boolean
  onStatus?: (status: EngineStatus) => void
  onLog?: (line: string) => void
  /** The engine is down and will not be restarted automatically (crash loop, missing Python). */
  onGiveUp?: (status: EngineStatus) => void
  healthTimeoutMs?: number
  maxAutoRestarts?: number
}

export function findFreePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = createServer()
    srv.unref()
    srv.on('error', reject)
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address()
      const port = typeof addr === 'object' && addr ? addr.port : 0
      srv.close(() => resolve(port))
    })
  })
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

export class EngineProcess {
  private child: ChildProcess | null = null
  private stopping = false
  private stderrTail: string[] = []
  private status: EngineStatus = {
    state: 'stopped',
    url: null,
    token: null,
    version: null,
    errorCode: null,
    errorDetail: null,
    restarts: 0,
  }

  constructor(private readonly opts: EngineOptions) {}

  getStatus(): EngineStatus {
    return { ...this.status }
  }

  private setStatus(patch: Partial<EngineStatus>): void {
    this.status = { ...this.status, ...patch }
    this.opts.onStatus?.(this.getStatus())
  }

  async start(): Promise<void> {
    if (this.child) return
    this.stopping = false
    this.stderrTail = []
    this.setStatus({ state: 'starting', url: null, token: null, version: null, errorCode: null, errorDetail: null })

    if (!existsSync(this.opts.pythonPath)) {
      this.setStatus({ state: 'crashed', errorCode: 'python_missing', errorDetail: this.opts.pythonPath })
      this.opts.onGiveUp?.(this.getStatus())
      return
    }

    const port = await findFreePort()
    const token = randomBytes(24).toString('hex')
    const url = `http://127.0.0.1:${port}`
    const child = spawn(
      this.opts.pythonPath,
      ['-m', 'streamcut_engine', '--port', String(port), '--log-dir', this.opts.logDir],
      {
        cwd: this.opts.engineDir,
        env: engineEnv(process.env, {
          ...this.opts.env, STREAMCUT_ENGINE_TOKEN: token, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8',
          STREAMCUT_APP_PID: String(process.pid), // lets the engine list the app's processes in the system widget
        }, this.opts.isolatePython ?? false),
        stdio: ['pipe', 'pipe', 'pipe'],
        windowsHide: true,
      },
    )
    this.child = child

    const onData = (chunk: Buffer) => {
      for (const line of chunk.toString('utf8').split(/\r?\n/)) {
        if (!line) continue
        this.stderrTail = [...this.stderrTail.slice(-19), line]
        this.opts.onLog?.(line)
      }
    }
    child.stdout?.on('data', onData)
    child.stderr?.on('data', onData)
    child.on('error', (err: NodeJS.ErrnoException) => {
      this.opts.onLog?.(`spawn error: ${err.message}`)
      // the process could not start at all: python.exe removed / blocked (antivirus quarantine, permissions)
      if (this.child === child && (err.code === 'ENOENT' || err.code === 'EPERM' || err.code === 'EACCES' || err.code === 'UNKNOWN')) {
        this.child = null
        this.setStatus({ state: 'crashed', url: null, token: null, errorCode: 'engine_blocked', errorDetail: `${err.code}: ${this.opts.pythonPath}` })
        this.opts.onGiveUp?.(this.getStatus())
      }
    })
    child.on('exit', (code, signal) => this.handleExit(child, code, signal))

    const health = await this.waitForHealth(url, token)
    if (this.child !== child) return // exited/stopped while waiting
    if (health) {
      this.setStatus({ state: 'running', url, token, version: health.version })
    } else {
      this.setStatus({ errorCode: 'engine_start_timeout', errorDetail: this.stderrTail.join('\n') })
      child.kill()
    }
  }

  private async waitForHealth(url: string, token: string): Promise<HealthResponse | null> {
    const deadline = Date.now() + (this.opts.healthTimeoutMs ?? 20_000)
    while (Date.now() < deadline && this.child) {
      try {
        const res = await fetch(`${url}/health`, { headers: { [ENGINE_TOKEN_HEADER]: token } })
        if (res.ok) return (await res.json()) as HealthResponse
      } catch {
        // not listening yet
      }
      await sleep(200)
    }
    return null
  }

  private handleExit(child: ChildProcess, code: number | null, signal: string | null): void {
    if (this.child !== child) return
    this.child = null
    if (this.stopping) {
      this.setStatus({ state: 'stopped', url: null, token: null })
      return
    }
    const detail = `exit code=${code} signal=${signal}\n${this.stderrTail.join('\n')}`
    this.setStatus({
      state: 'crashed',
      url: null,
      token: null,
      errorCode: this.status.errorCode ?? 'engine_crashed',
      errorDetail: detail,
    })
    if (this.status.restarts < (this.opts.maxAutoRestarts ?? 3)) {
      const attempt = this.status.restarts + 1
      this.setStatus({ restarts: attempt })
      setTimeout(() => {
        if (!this.stopping && !this.child) void this.start()
      }, 1000 * attempt)
    } else {
      this.opts.onGiveUp?.(this.getStatus())
    }
  }

  async stop(timeoutMs = 3000): Promise<void> {
    const child = this.child
    this.stopping = true
    if (!child) {
      this.setStatus({ state: 'stopped' })
      return
    }
    const exited = new Promise<void>((r) => child.once('exit', () => r()))
    child.stdin?.end() // engine exits when stdin closes
    const timedOut = await Promise.race([exited.then(() => false), sleep(timeoutMs).then(() => true)])
    if (timedOut) {
      child.kill()
      await exited
    }
  }

  async restart(): Promise<void> {
    await this.stop()
    this.setStatus({ restarts: 0 })
    await this.start()
  }
}
