import type { ComponentType } from 'react'
import { Header } from './components/header/Header'
import { Sidebar } from './components/sidebar/Sidebar'
import { useEngineConnection } from './hooks/useEngineConnection'
import { useNavigation, type Screen } from './store/navigation'
import { SettingsScreen } from './screens/SettingsScreen'
import {
  CompositionScreen,
  EditorScreen,
  ExportScreen,
  HistoryScreen,
  MomentsScreen,
  SourceScreen,
} from './screens/stubs'

const SCREENS: Record<Screen, ComponentType> = {
  source: SourceScreen,
  moments: MomentsScreen,
  composition: CompositionScreen,
  editor: EditorScreen,
  export: ExportScreen,
  history: HistoryScreen,
  settings: SettingsScreen,
}

export function App() {
  useEngineConnection()
  const screen = useNavigation((s) => s.screen)
  const Current = SCREENS[screen]

  return (
    <div className="flex h-full">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Header />
        <main className="min-h-0 flex-1">
          <Current />
        </main>
      </div>
    </div>
  )
}
