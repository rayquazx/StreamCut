import { useTranslation } from 'react-i18next'
import { useNavigation } from '../../store/navigation'
import { SystemWidget } from './SystemWidget'

export function Header() {
  const { t } = useTranslation()
  const screen = useNavigation((s) => s.screen)

  return (
    // Right padding leaves room for the Windows caption buttons (titleBarOverlay).
    <header className="app-drag flex h-14 shrink-0 items-center justify-between gap-4 border-b border-border px-6 [.platform-win32_&]:pr-[150px]">
      <h1 className="text-sm font-medium text-muted">{t(`nav.${screen}`)}</h1>
      <SystemWidget />
    </header>
  )
}
