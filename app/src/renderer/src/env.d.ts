/// <reference types="vite/client" />
import type { StreamcutBridge } from '../../preload/api'

declare global {
  interface Window {
    /** Exposed by the preload script; undefined in unit tests / plain browser. */
    streamcut?: StreamcutBridge
  }
}
