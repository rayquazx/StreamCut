import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Sparkles } from 'lucide-react'
import type { MomentCategory, StreamerProfile } from '@streamcut/shared'
import { Button, Card, CardTitle } from '../../components/ui'
import { CATEGORY_EMOJI } from '../../lib/analysis'
import { notifyError } from '../../lib/notify'
import { isActive, useEngineStore } from '../../store/engine'
import { CATEGORIES, useMomentsStore } from '../../store/moments'
import { useProjectStore } from '../../store/project'

const split = (text: string) =>
  text
    .split(/[,\s]+/)
    .map((s) => s.trim())
    .filter(Boolean)

/** «Профиль стримера»: the streamer's own emotes, what the engine learned, and "ask the AI again". */
export function ProfilePanel() {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const projectId = useProjectStore((s) => s.current?.id)
  const running = useEngineStore((s) => Object.values(s.tasks).some((x) => x.ref === projectId && isActive(x)))
  const { classifier, moments, startAnalysis, busy } = useMomentsStore()
  const [profile, setProfile] = useState<StreamerProfile | null>(null)
  const [drafts, setDrafts] = useState<Partial<Record<MomentCategory, string>>>({})

  // Re-read after each list reload: votes and relabels change the corrections count.
  useEffect(() => {
    if (!client || !projectId) return
    let alive = true
    client
      .getStreamerProfile(projectId)
      .then((p) => alive && setProfile(p))
      .catch((err) => notifyError(err, 'profile', { once: 'profile-load' }))
    return () => {
      alive = false
    }
  }, [client, projectId, moments])

  if (!profile) return null

  const save = async (cat: MomentCategory) => {
    const text = drafts[cat]
    if (text == null || !client || !projectId) return
    const custom_emotes = { ...profile.custom_emotes, [cat]: split(text) }
    try {
      setProfile(await client.updateStreamerProfile(projectId, { custom_emotes }))
      setDrafts((d) => ({ ...d, [cat]: undefined }))
    } catch (err) {
      notifyError(err, 'profile')
    }
  }

  const num = (v: number, digits = 1) => v.toLocaleString(i18n.language, { maximumFractionDigits: digits })
  const stats = [
    t('moments.profile.vods', { count: profile.vods }),
    t('moments.profile.feedback', { count: profile.feedback }),
    profile.baseline_lufs != null && t('moments.profile.loudness', { value: num(profile.baseline_lufs) }),
    profile.baseline_chat_rate != null && t('moments.profile.chat', { value: num(profile.baseline_chat_rate) }),
  ].filter(Boolean)

  return (
    <Card className="flex flex-col gap-4 p-4" data-testid="profile-panel">
      <div>
        <CardTitle>{t('moments.profile.title')}</CardTitle>
        <p className="mt-1 text-sm font-medium">{profile.name}</p>
        <p className="num mt-0.5 text-xs text-subtle">{stats.join(' · ')}</p>
      </div>
      <div className="flex flex-col gap-2">
        <p className="text-xs text-subtle">{t('moments.profile.emotesHint')}</p>
        {CATEGORIES.map((cat) => (
          <label key={cat} className="flex items-center gap-2 text-xs">
            <span className="w-6 shrink-0 text-center" aria-hidden>
              {CATEGORY_EMOJI[cat]}
            </span>
            <input
              aria-label={t('moments.profile.emotesFor', { category: t(`moments.category.${cat}`) })}
              value={drafts[cat] ?? (profile.custom_emotes?.[cat] ?? []).join(', ')}
              placeholder={t(`moments.profile.placeholder.${cat}`)}
              onChange={(e) => setDrafts((d) => ({ ...d, [cat]: e.target.value }))}
              onBlur={() => void save(cat)}
              onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
              className="min-w-0 flex-1 rounded-lg border border-border bg-bg px-2 py-1.5 text-fg placeholder:text-subtle"
            />
          </label>
        ))}
      </div>
      <div className="flex flex-col gap-1.5">
        <Button
          variant="secondary"
          disabled={!classifier || running || busy}
          onClick={() => void startAnalysis(undefined, true)}
        >
          <Sparkles className="size-4" aria-hidden />
          {t('moments.profile.reclassify')}
        </Button>
        <p className="text-xs text-subtle">
          {classifier ? t('moments.profile.reclassifyHint') : t('moments.profile.reclassifyNoAi')}
        </p>
      </div>
    </Card>
  )
}
