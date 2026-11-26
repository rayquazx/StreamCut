import { useTranslation } from 'react-i18next'
import { RecentProjects } from './source/RecentProjects'
import { ScreenLayout, StubCard } from './ScreenLayout'

export function EditorScreen() {
  const { t } = useTranslation()
  return (
    <ScreenLayout title={t('screens.editor.title')} subtitle={t('screens.editor.subtitle')} hint={t('screens.editor.hint')}>
      <StubCard text={t('screens.editor.placeholder')} stage={5} />
    </ScreenLayout>
  )
}

export function ExportScreen() {
  const { t } = useTranslation()
  return (
    <ScreenLayout title={t('screens.export.title')} subtitle={t('screens.export.subtitle')} hint={t('screens.export.hint')}>
      <StubCard text={t('screens.export.placeholder')} stage={6} />
    </ScreenLayout>
  )
}

export function HistoryScreen() {
  const { t } = useTranslation()
  return (
    <ScreenLayout title={t('screens.history.title')} subtitle={t('screens.history.subtitle')} hint={t('screens.history.hint')}>
      <RecentProjects limit={50} />
    </ScreenLayout>
  )
}
