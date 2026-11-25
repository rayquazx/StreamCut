// Wires the main-process engine status (IPC) and the engine WebSocket into the store.
import { useEffect } from 'react'
import { EngineEvents } from '../api/engineEvents'
import { useEngineStore } from '../store/engine'

export function useEngineConnection(): void {
  const status = useEngineStore((s) => s.status)

  useEffect(() => {
    const bridge = window.streamcut
    if (!bridge) return
    const { setStatus } = useEngineStore.getState()
    void bridge.engine.getStatus().then(setStatus)
    return bridge.engine.onStatus(setStatus)
  }, [])

  const url = status?.state === 'running' ? status.url : null
  const token = status?.state === 'running' ? status.token : null

  useEffect(() => {
    if (!url || !token) return
    const { applyMessage, setConnected } = useEngineStore.getState()
    const events = new EngineEvents(url, token, { onMessage: applyMessage, onConnectionChange: setConnected })
    return () => {
      events.close()
      setConnected(false)
    }
  }, [url, token])
}
