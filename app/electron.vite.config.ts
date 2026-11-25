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
  },
})
