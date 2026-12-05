import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SecretVault, pushSecrets, type SecretBox } from './secrets'

const KEY = 'sk-ant-secret-0123456789'
const dirs: string[] = []
afterEach(() => {
  dirs.splice(0).forEach((d) => rmSync(d, { recursive: true, force: true }))
  vi.unstubAllGlobals()
})

/** Reversible stand-in for DPAPI: enough to prove the plain key never lands on disk. */
const box = (available = true): SecretBox => ({
  isEncryptionAvailable: () => available,
  encryptString: (s) => Buffer.from([...Buffer.from(s)].map((b) => b ^ 0x5a)),
  decryptString: (b) => Buffer.from([...b].map((x) => x ^ 0x5a)).toString(),
})

function file(): string {
  const d = mkdtempSync(join(tmpdir(), 'sc-secrets-'))
  dirs.push(d)
  return join(d, 'secrets.bin')
}

describe('SecretVault', () => {
  it('stores the key encrypted, reads it back after a restart and forgets it', async () => {
    const path = file()
    const vault = new SecretVault(path, box())
    expect(await vault.status()).toEqual({ available: true, llmKey: false })
    expect(await vault.setLlmKey(`  ${KEY}  `)).toEqual({ available: true, llmKey: true })
    expect(readFileSync(path, 'utf-8')).not.toContain(KEY)

    const again = new SecretVault(path, box()) // next launch
    expect(await again.llmKey()).toBe(KEY)
    expect(await again.setLlmKey(null)).toEqual({ available: true, llmKey: false })
    expect(existsSync(path)).toBe(false)
  })

  it('refuses to save without secure storage instead of writing the key in clear', async () => {
    const path = file()
    await expect(new SecretVault(path, box(false)).setLlmKey(KEY)).rejects.toThrow(/secure storage/)
    expect(existsSync(path)).toBe(false)
  })
})

describe('pushSecrets', () => {
  it('sends the key to the engine with its token', async () => {
    const fetchMock = vi.fn(async () => new Response('{"llm_key_set":true}', { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    await pushSecrets('http://127.0.0.1:1', 'tok', KEY)
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('http://127.0.0.1:1/secrets')
    expect(init.method).toBe('PUT')
    expect(JSON.parse(String(init.body))).toEqual({ llm_api_key: KEY })
  })
})
