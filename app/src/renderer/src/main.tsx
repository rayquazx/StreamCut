import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter'
import '@fontsource-variable/jetbrains-mono'
import './styles/index.css'
import './i18n'
import { App } from './App'

// Platform class drives platform-specific spacing (traffic lights / caption buttons).
document.documentElement.classList.add(`platform-${window.streamcut?.platform ?? 'web'}`)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
