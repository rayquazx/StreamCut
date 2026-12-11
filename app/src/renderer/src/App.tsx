import { useEffect, type ComponentType } from 'react'
import { Header } from './components/header/Header'
import { Notifications } from './components/Notifications'
import { GlobalDrop } from './components/GlobalDrop'
import { Sidebar } from './components/sidebar/Sidebar'
import { UpdateBanner } from './components/UpdateBanner'
import { useEngineConnection } from './hooks/useEngineConnection'
import { useMomentsSync } from './hooks/useMomentsSync'
import { useProjectSync } from './hooks/useProjectSync'
import { useTaskFailureToasts } from './hooks/useTaskFailureToasts'
import { useWatchNotifications } from './hooks/useWatchNotifications'
import { useNavigation, type Screen } from './store/navigation'
import { SettingsScreen } from './screens/SettingsScreen'
import { HistoryScreen } from './screens/HistoryScreen'
import { ChannelsScreen } from './screens/channels/ChannelsScreen'
import { LibraryScreen } from './screens/library/LibraryScreen'
import { ExportScreen } from './screens/export/ExportScreen'
import { useEngineStore } from './store/engine'
import { useSettingsStore } from './store/settings'
import { useSetupStore } from './store/setup'
import { FirstSetupScreen } from './screens/FirstSetupScreen'
import { SetupWizard } from './screens/setup/SetupWizard'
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
  library: LibraryScreen,
  channels: ChannelsScreen,
  history: HistoryScreen,
  settings: SettingsScreen,
}

export function App() {
  useEngineConnection()
  useSettingsSync()
  useProjectSync()
  useMomentsSync()
  useTaskFailureToasts()
  useWatchNotifications()
  useFirstSetupCheck()
  const screen = useNavigation((s) => s.screen)
  const wizard = useSettingsStore((s) => s.view?.settings.setup_completed === false)
  const setup = useSetupStore((s) => (s.phase === 'needed' || s.phase === 'downloading' || s.phase === 'failed') && !s.skipped)
  const Current = wizard ? SetupWizard : setup ? FirstSetupScreen : SCREENS[screen]

  return (
    <div className="flex h-full">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Header />
        <UpdateBanner />
        <main className="min-h-0 flex-1">
          <Current />
        </main>
      </div>
      <Notifications />
      <GlobalDrop />
    </div>
  )
}

/** Missing models once the engine is up and the chosen Whisper model is known (settings loaded).
 *  Not while the first-run wizard is open: there the user picks the model before anything downloads. */
function useFirstSetupCheck(): void {
  const client = useEngineStore((s) => s.client)
  const ready = useSettingsStore((s) => s.view !== null && s.view.settings.setup_completed !== false)
  // on (re)connect / wizard finished only: switching to medium in Settings is handled there (ModelCard downloads it)
  useEffect(() => {
    if (client && ready) void useSetupStore.getState().check(useSettingsStore.getState().whisperModel)
  }, [client, ready])
}

/** Engine-side settings (language, model, limits) are loaded whenever the engine (re)connects. */
function useSettingsSync(): void {
  const client = useEngineStore((s) => s.client)
  useEffect(() => {
    if (client) void useSettingsStore.getState().load()
  }, [client])
}
