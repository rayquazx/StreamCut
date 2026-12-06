import { useTranslation } from 'react-i18next'
import { errorText } from '../../lib/errors'
import { isActive, useEngineStore } from '../../store/engine'
import { filterAndSort, useMomentsStore } from '../../store/moments'
import { useProjectStore } from '../../store/project'
import { ScreenLayout } from '../ScreenLayout'
import { AnalysisProgress, AnalysisStart } from './AnalysisPanel'
import { MomentList } from './MomentList'
import { MomentPreview } from './MomentPreview'
import { LabelingPanel } from './LabelingPanel'
import { PerfPanel } from './PerfPanel'
import { ProfilePanel } from './ProfilePanel'
import { SelectionPanel, WhyPanel } from './SidePanels'

export function MomentsScreen() {
  const { t, i18n } = useTranslation()
  const project = useProjectStore((s) => s.current)
  const task = useEngineStore((s) =>
    Object.values(s.tasks).find((x) => x.kind === 'analysis' && x.ref === project?.id && isActive(x)),
  )
  const { ready, moments, filter, sort, visible, activeId, error } = useMomentsStore()
  const list = filterAndSort(moments, filter, sort)
  const active = list.slice(0, visible).find((m) => m.id === activeId) ?? list[0]
  const analysisDone = project?.analysis?.status === 'done'

  return (
    <ScreenLayout title={t('screens.moments.title')} subtitle={t('screens.moments.subtitle')} hint={t('screens.moments.hint')}>
      <div className="flex flex-col gap-6">
        {task ? <AnalysisProgress task={task} /> : (!ready || !analysisDone) && <AnalysisStart />}
        {error && ready && <p className="text-sm text-danger">{errorText(t, error, i18n.language)}</p>}
        {ready && (
          <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
            <MomentList list={list} activeId={active?.id} />
            <div className="flex flex-col gap-6">
              {active && <MomentPreview moment={active} />}
              {active && <WhyPanel moment={active} />}
              <SelectionPanel />
              <ProfilePanel />
              <LabelingPanel />
              <PerfPanel />
            </div>
          </div>
        )}
      </div>
    </ScreenLayout>
  )
}
