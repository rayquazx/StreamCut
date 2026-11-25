import { useTranslation } from 'react-i18next'
import { ScreenLayout } from '../ScreenLayout'
import { FileImportCard } from './FileImportCard'
import { LinkCard } from './LinkCard'
import { PreviewCard } from './PreviewCard'
import { RecentProjects } from './RecentProjects'

export function SourceScreen() {
  const { t } = useTranslation()
  return (
    <ScreenLayout title={t('screens.source.title')} subtitle={t('screens.source.subtitle')} hint={t('screens.source.hint')}>
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="flex min-w-0 flex-col gap-6">
          <LinkCard />
          <FileImportCard />
        </div>
        <div className="flex flex-col gap-6">
          <PreviewCard />
          <RecentProjects />
        </div>
      </div>
    </ScreenLayout>
  )
}
