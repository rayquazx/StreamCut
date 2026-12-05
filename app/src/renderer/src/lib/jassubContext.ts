// JASSUB asks for `desynchronized: true` (low-latency canvas) in every renderer. On Windows,
// Chromium presents a desynchronized WebGL canvas through its own DirectComposition swap chain,
// which drops alpha on some drivers (seen on NVIDIA RTX + AMD iGPU laptops): the transparent
// subtitle layer turns solid black on screen and hides the preview under it, while DevTools
// screenshots (compositor readback) still look fine. We render on demand, so low latency buys
// nothing: force the normal composited path.

type GetContext = OffscreenCanvas['getContext']

/** Wraps OffscreenCanvas.getContext so contexts are never desynchronized. Idempotent. */
export function forceSynchronizedContexts(proto: { getContext: GetContext } | undefined = globalThis.OffscreenCanvas?.prototype): void {
  if (!proto || (proto.getContext as { __synced?: boolean }).__synced) return
  const original = proto.getContext
  const patched = function (this: OffscreenCanvas, type: string, options?: unknown) {
    const opts = options && typeof options === 'object' ? { ...options, desynchronized: false } : options
    return (original as (this: OffscreenCanvas, t: string, o?: unknown) => unknown).call(this, type, opts)
  }
  ;(patched as { __synced?: boolean }).__synced = true
  proto.getContext = patched as GetContext
}
