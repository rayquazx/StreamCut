import { useTranslation } from 'react-i18next'
import { RecentProjects } from './source/RecentProjects'
import { ScreenLayout } from './ScreenLayout'

export function HistoryScreen() {
  const { t } = useTranslation()
  return (
    <ScreenLayout title={t('screens.history.title')} subtitle={t('screens.history.subtitle')} hint={t('screens.history.hint')}>
      <RecentProjects limit={50} />
    </ScreenLayout>
  )
}
