import { useEffect, type ComponentType } from 'react'
import { Header } from './components/header/Header'
import { Sidebar } from './components/sidebar/Sidebar'
import { useEngineConnection } from './hooks/useEngineConnection'
import { useMomentsSync } from './hooks/useMomentsSync'
import { useProjectSync } from './hooks/useProjectSync'
import { useNavigation, type Screen } from './store/navigation'
import { SettingsScreen } from './screens/SettingsScreen'
import { HistoryScreen } from './screens/stubs'
import { ExportScreen } from './screens/export/ExportScreen'
import { useEngineStore } from './store/engine'
import { useSettingsStore } from './store/settings'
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
  useSettingsSync()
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

/** Engine-side settings (language, model, limits) are loaded whenever the engine (re)connects. */
function useSettingsSync(): void {
  const client = useEngineStore((s) => s.client)
  useEffect(() => {
    if (client) void useSettingsStore.getState().load()
  }, [client])
}
