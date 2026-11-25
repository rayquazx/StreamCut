import { useTranslation } from 'react-i18next'
import { Link2, Upload } from 'lucide-react'
import { Button, Card } from '../components/ui'
import { useNavigation } from '../store/navigation'
import { ScreenLayout, StubCard } from './ScreenLayout'

export function SourceScreen() {
  const { t } = useTranslation()
  return (
    <ScreenLayout title={t('screens.source.title')} subtitle={t('screens.source.subtitle')} hint={t('screens.source.hint')}>
      <Card className="flex flex-col gap-4">
        <div className="flex h-12 items-center gap-3 rounded-ctl border border-border bg-bg px-4 text-sm text-subtle">
          <Link2 className="size-4" aria-hidden />
          {t('screens.source.placeholder')}
        </div>
        <div className="flex min-h-48 flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-border text-muted">
          <Upload className="size-6" aria-hidden />
          <span className="text-sm">{t('common.comingInStage', { stage: 2 })}</span>
        </div>
      </Card>
    </ScreenLayout>
  )
}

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
      <StubCard text={t('screens.history.placeholder')} stage={2} />
    </ScreenLayout>
  )
}
