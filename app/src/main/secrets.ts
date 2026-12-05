// The user's optional AI provider key. Encrypted with Electron safeStorage (Windows: DPAPI, macOS: Keychain)
// into <data dir>/secrets.bin, decrypted only in the main process and handed to the engine (PUT /secrets,
// kept in its memory) after every engine start. The renderer only learns whether a key is saved.
import { existsSync } from 'node:fs'
import { readFile, rename, rm, writeFile } from 'node:fs/promises'
import { ENGINE_TOKEN_HEADER } from '@streamcut/shared'

/** The parts of Electron's safeStorage used here (injectable for tests). */
export interface SecretBox {
  isEncryptionAvailable(): boolean
  encryptString(plain: string): Buffer
  decryptString(encrypted: Buffer): string
}

export interface SecretsStatus {
  /** Encryption works on this machine (false e.g. on Linux without a keyring). */
  available: boolean
  llmKey: boolean
}

const MAX_KEY_LENGTH = 500

export class SecretVault {
  private key: string | null = null
  private loaded = false

  constructor(private readonly file: string, private readonly box: SecretBox) {}

  async load(): Promise<void> {
    this.loaded = true
    if (!existsSync(this.file) || !this.box.isEncryptionAvailable()) return
    const data = JSON.parse(await readFile(this.file, 'utf-8')) as { llm_api_key?: string }
    this.key = data.llm_api_key ? this.box.decryptString(Buffer.from(data.llm_api_key, 'base64')) : null
  }

  async status(): Promise<SecretsStatus> {
    if (!this.loaded) await this.load()
    return { available: this.box.isEncryptionAvailable(), llmKey: Boolean(this.key) }
  }

  /** Main process only: never send this to the renderer. */
  async llmKey(): Promise<string | null> {
    if (!this.loaded) await this.load()
    return this.key
  }

  /** Save (or with null / '' forget) the key; the file is written atomically. */
  async setLlmKey(value: unknown): Promise<SecretsStatus> {
    const key = typeof value === 'string' ? value.trim() : ''
    if (key.length > MAX_KEY_LENGTH) throw new Error('key too long')
    if (!key) {
      this.key = null
      await rm(this.file, { force: true })
      return this.status()
    }
    if (!this.box.isEncryptionAvailable()) throw new Error('secure storage is not available on this system')
    const tmp = `${this.file}.tmp`
    await writeFile(tmp, JSON.stringify({ llm_api_key: this.box.encryptString(key).toString('base64') }), 'utf-8')
    await rename(tmp, this.file)
    this.key = key
    this.loaded = true
    return this.status()
  }
}

/** Hand the key to a running engine (memory only there). */
export async function pushSecrets(url: string, token: string, llmKey: string | null): Promise<void> {
  const res = await fetch(`${url}/secrets`, {
    method: 'PUT',
    headers: { [ENGINE_TOKEN_HEADER]: token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ llm_api_key: llmKey }),
  })
  if (!res.ok) throw new Error(`engine refused the secrets: HTTP ${res.status}`)
}
