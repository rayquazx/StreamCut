import { useTranslation } from 'react-i18next'
import { Button } from '../components/ui'
import { RecentProjects } from './source/RecentProjects'
import { useNavigation } from '../store/navigation'
import { ScreenLayout, StubCard } from './ScreenLayout'

export function MomentsScreen() {
  const { t } = useTranslation()
  return (
    <ScreenLayout title={t('screens.moments.title')} subtitle={t('screens.moments.subtitle')} hint={t('screens.moments.hint')}>
      <StubCard text={t('screens.moments.placeholder')} stage={3} />
    </ScreenLayout>
  )
}

export function CompositionScreen() {
  const { t } = useTranslation()
  const go = useNavigation((s) => s.go)
  return (
    <ScreenLayout
      title={t('screens.composition.title')}
      subtitle={t('screens.composition.subtitle')}
      hint={t('screens.composition.hint')}
    >
      <StubCard text={t('screens.composition.placeholder')} stage={4}>
        <Button variant="secondary" size="sm" onClick={() => go('editor')}>
          {t('screens.composition.openEditor')}
        </Button>
      </StubCard>
    </ScreenLayout>
  )
}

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
