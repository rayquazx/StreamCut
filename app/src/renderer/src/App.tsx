import type { ComponentType } from 'react'
import { Header } from './components/header/Header'
import { Sidebar } from './components/sidebar/Sidebar'
import { useEngineConnection } from './hooks/useEngineConnection'
import { useMomentsSync } from './hooks/useMomentsSync'
import { useProjectSync } from './hooks/useProjectSync'
import { useNavigation, type Screen } from './store/navigation'
import { SettingsScreen } from './screens/SettingsScreen'
import { ExportScreen, HistoryScreen } from './screens/stubs'
import { EditorScreen } from './screens/editor/EditorScreen'
import { MomentsScreen } from './screens/moments/MomentsScreen'
import { CompositionScreen } from './screens/composition/CompositionScreen'
import { SourceScreen } from './screens/source/SourceScreen'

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
  useProjectSync()
  useMomentsSync()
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
