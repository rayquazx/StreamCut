import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Film, FolderOpen } from 'lucide-react'
import { Badge, Card, CardTitle } from '../../components/ui'
import { formatBytes, formatDuration, qualityLabel } from '../../lib/format'
import { useEngineStore } from '../../store/engine'
import { useProjectStore } from '../../store/project'
import { useSourceStore } from '../../store/source'
import { FastModeInfo } from './FastModeInfo'
import { sizeText } from './LinkCard'

interface PreviewData {
  poster: string | null
  title: string
  rows: Array<[string, ReactNode]>
  folder?: string
}

export function PreviewCard() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const probe = useSourceStore((s) => s.probe)
  const qualityId = useSourceStore((s) => s.qualityId)
  const project = useProjectStore((s) => s.current)
  const version = useProjectStore((s) => s.version)
  const client = useEngineStore((s) => s.client)
  const k = (key: string) => t(`screens.source.preview.${key}`)

  let data: PreviewData | null = null
  if (probe && (!project || probe.url !== project.source.url)) {
    const q = probe.qualities.find((x) => x.id === qualityId)
    data = {
      poster: probe.thumbnail_url ?? null,
      title: probe.title,
      rows: [
        [k('channel'), probe.channel ?? '—'],
        [k('duration'), formatDuration(probe.duration_s)],
        [k('quality'), q?.label ?? '—'],
        [k('size'), sizeText(q, lang, t('screens.source.link.approx')) ?? '—'],
        ...(probe.platform === 'twitch' ? ([[k('chat'), probe.has_chat ? k('chatYes') : k('chatNo')]] as Array<[string, ReactNode]>) : []),
      ],
    }
  } else if (project) {
    const m = project.metadata
    const isFile = project.source.kind === 'file'
    data = {
      poster: project.paths?.poster && client ? client.posterUrl(project.id, version) : (m.thumbnail_url ?? null),
      title: m.title,
      folder: project.dir,
      rows: [
        ...(isFile
          ? ([[k('file'), <span className="break-all">{project.source.file_path}</span>]] as Array<[string, ReactNode]>)
          : ([[k('channel'), m.channel ?? '—']] as Array<[string, ReactNode]>)),
        [k('duration'), formatDuration(m.duration_s)],
        [k('quality'), (project.source.quality_label ?? qualityLabel(m.height, m.fps)) || '—'],
        [k('size'), formatBytes(m.size_bytes, lang)],
        ...(m.video_codec ? ([[k('codecs'), [m.video_codec, m.audio_codec].filter(Boolean).join(' / ')]] as Array<[string, ReactNode]>) : []),
      ],
    }
  }

  return (
    <Card className="flex flex-col gap-4">
      <CardTitle
        aside={
          project && data?.folder ? (
            <button
              type="button"
              onClick={() => void window.streamcut?.showInFolder(project.dir)}
              className="text-subtle hover:text-fg"
              title={t('project.openFolder')}
              aria-label={t('project.openFolder')}
            >
              <FolderOpen className="size-4" aria-hidden />
            </button>
          ) : null
        }
      >
        {k('title')}
      </CardTitle>
      {data ? <PreviewBody data={data} /> : <EmptyPreview text={k('empty')} />}
    </Card>
  )
}

function PreviewBody({ data }: { data: PreviewData }) {
  const project = useProjectStore((s) => s.current)
  const { t } = useTranslation()
  return (
    <>
      <Poster src={data.poster} />
      <div className="flex items-start justify-between gap-2">
        <h3 className="line-clamp-2 text-sm font-semibold" title={data.title}>
          {data.title}
        </h3>
        {data.folder && project && <Badge tone={project.status === 'ready' ? 'success' : 'neutral'}>{t(`project.status.${project.status}`)}</Badge>}
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
        {data.rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-subtle">{label}</dt>
            <dd className="num min-w-0 text-right text-muted">{value}</dd>
          </div>
        ))}
      </dl>
      {data.folder && project?.source.kind === 'url' && <FastModeInfo project={project} />}
    </>
  )
}

function Poster({ src }: { src: string | null }) {
  const [failed, setFailed] = useState<string | null>(null)
  const show = src && failed !== src
  return (
    <div className="relative aspect-video overflow-hidden rounded-xl bg-surface-2">
      {show ? (
        <img src={src} alt="" className="size-full object-cover" onError={() => setFailed(src)} draggable={false} />
      ) : (
        <div className="grid size-full place-items-center text-subtle">
          <Film className="size-8" aria-hidden />
        </div>
      )}
    </div>
  )
}

function EmptyPreview({ text }: { text: string }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-border p-6 text-center">
      <Film className="size-8 text-subtle" aria-hidden />
      <p className="max-w-60 text-sm text-muted">{text}</p>
    </div>
  )
}
