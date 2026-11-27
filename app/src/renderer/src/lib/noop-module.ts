// Replaces `rvfc-polyfill` (imported by JASSUB for old browsers). Electron's Chromium has
// requestVideoFrameCallback natively, and the polyfill is GPL-3.0: keeping it out of the bundle
// keeps the renderer free of GPL code (see THIRD_PARTY_NOTICES.md).
export {}
