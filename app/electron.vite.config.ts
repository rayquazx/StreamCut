import { execSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { defineConfig } from 'electron-vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// @streamcut/shared is a TS-source workspace package, so it must be bundled, not externalized.
// electron-updater too: the packaged app ships no node_modules (electron-builder.yml `files`).
const externalizeDeps = { exclude: ['@streamcut/shared', 'electron-updater'] }

const pkg = JSON.parse(readFileSync(resolve(import.meta.dirname, 'package.json'), 'utf8')) as { version: string }
/** Build id shown in Settings → About: short commit + date. */
function buildId(): string {
  const date = new Date().toISOString().slice(0, 10)
  try {
    const sha = execSync('git rev-parse --short HEAD', { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim()
    return sha + ' · ' + date
  } catch {
    return date
  }
}

export default defineConfig({
  main: {
    build: { externalizeDeps },
  },
  preload: {
    build: {
      externalizeDeps,
      rollupOptions: {
        // Sandboxed preload scripts must be CommonJS.
        output: { format: 'cjs', entryFileNames: '[name].cjs' },
      },
    },
  },
  renderer: {
    resolve: {
      alias: {
        '@renderer': resolve(import.meta.dirname, 'src/renderer/src'),
        // GPL-3.0 polyfill not needed in Chromium: never bundle it (licence)
        'rvfc-polyfill': resolve(import.meta.dirname, 'src/renderer/src/lib/noop-module.ts'),
      },
    },
    plugins: [react(), tailwindcss()],
    define: { __APP_VERSION__: JSON.stringify(pkg.version), __APP_BUILD__: JSON.stringify(buildId()) },
    // JASSUB loads its worker and wasm via new URL(..., import.meta.url): keep it out of pre-bundling
    // (its CommonJS deps still need pre-bundling; ESM abslink stays raw so 'abslink' and 'abslink/w3c' share one instance)
    optimizeDeps: {
      exclude: ['jassub', 'abslink', 'lfa-ponyfill'],
      include: ['jassub > throughput'],
    },
    worker: { format: 'es' },
  },
})
