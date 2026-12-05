// WebSocket event stream from the engine with automatic reconnect.
import type { WsServerMessage } from '@streamcut/shared'
import { logWarn } from '../lib/notify'

export interface EngineEventHandlers {
  onMessage(msg: WsServerMessage): void
  onConnectionChange(connected: boolean): void
}

export class EngineEvents {
  private ws: WebSocket | null = null
  private closed = false
  private attempt = 0
  private timer: ReturnType<typeof setTimeout> | null = null

  constructor(
    private readonly baseUrl: string,
    private readonly token: string,
    private readonly handlers: EngineEventHandlers,
  ) {
    this.connect()
  }

  private connect(): void {
    const wsUrl = `${this.baseUrl.replace(/^http/, 'ws')}/ws?token=${encodeURIComponent(this.token)}`
    const ws = new WebSocket(wsUrl)
    this.ws = ws
    ws.onopen = () => {
      this.attempt = 0
      this.handlers.onConnectionChange(true)
    }
    ws.onmessage = (e) => {
      try {
        this.handlers.onMessage(JSON.parse(String(e.data)) as WsServerMessage)
      } catch (err) {
        logWarn('ws', 'malformed WebSocket frame ignored', err)
      }
    }
    ws.onclose = () => {
      this.handlers.onConnectionChange(false)
      if (this.closed) return
      const delay = Math.min(5000, 250 * 2 ** this.attempt++)
      this.timer = setTimeout(() => this.connect(), delay)
    }
  }

  close(): void {
    this.closed = true
    if (this.timer) clearTimeout(this.timer)
    this.ws?.close()
  }
}
