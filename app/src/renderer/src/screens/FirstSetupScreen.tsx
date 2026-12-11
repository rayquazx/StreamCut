import { useTranslation } from 'react-i18next'
import { Download, RotateCw, Scissors } from 'lucide-react'
import { Button, Card, HintBar } from '../components/ui'
import { formatBytes } from '../lib/format'
import { useSetupStore } from '../store/setup'
import { DownloadProgress } from './setup/DownloadProgress'

/** Missing models after the first-run wizard (e.g. deleted, or another Whisper chosen): downloads
 *  them once, with progress. The wizard itself is screens/setup/SetupWizard. */
export function FirstSetupScreen() {
  const { t, i18n } = useTranslation()
  const { phase, queue, start, skip } = useSetupStore()
  const total = queue.reduce((sum, m) => sum + m.approx_bytes, 0)

  return (
    <div className="flex h-full items-center justify-center overflow-y-auto p-8" data-testid="first-setup">
      <div className="flex w-full max-w-xl flex-col gap-4">
        <Card className="flex flex-col gap-5 p-7">
          <div className="flex items-center gap-3">
            <span className="flex size-10 items-center justify-center rounded-xl bg-accent-gradient">
              <Scissors className="size-5 text-white" aria-hidden />
            </span>
            <div>
              <h1 className="text-xl font-semibold">{t('setup.title')}</h1>
              <p className="text-sm text-muted">{t('setup.subtitle', { size: formatBytes(total, i18n.language) })}</p>
            </div>
          </div>

          <DownloadProgress />

          <div className="flex items-center justify-end gap-2">
            <Button variant="ghost" onClick={skip}>
              {t('setup.later')}
            </Button>
            {phase === 'failed' ? (
              <Button variant="primary" onClick={() => void start()}>
                <RotateCw className="size-4" aria-hidden />
                {t('common.retry')}
              </Button>
            ) : phase === 'needed' ? (
              <Button variant="primary" onClick={() => void start()}>
                <Download className="size-4" aria-hidden />
                {t('setup.download')}
              </Button>
            ) : null}
          </div>
        </Card>
        <HintBar>{t('setup.hint')}</HintBar>
      </div>
    </div>
  )
}
