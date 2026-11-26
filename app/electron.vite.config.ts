import { resolve } from 'node:path'
import { defineConfig } from 'electron-vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// @streamcut/shared is a TS-source workspace package, so it must be bundled, not externalized.
const externalizeDeps = { exclude: ['@streamcut/shared'] }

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
      alias: { '@renderer': resolve(import.meta.dirname, 'src/renderer/src') },
    },
    plugins: [react(), tailwindcss()],
    // JASSUB loads its worker and wasm via new URL(..., import.meta.url): keep it out of pre-bundling
    // (its CommonJS deps still need pre-bundling; ESM abslink stays raw so 'abslink' and 'abslink/w3c' share one instance)
    optimizeDeps: {
      exclude: ['jassub', 'abslink', 'lfa-ponyfill'],
      include: ['jassub > throughput', 'jassub > rvfc-polyfill'],
    },
    worker: { format: 'es' },
  },
})
