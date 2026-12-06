import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Copy, Music, RefreshCw, Trash2 } from 'lucide-react'
import { Button, Card, CardTitle } from '../../components/ui'
import { useEditorStore } from '../../store/editor'
import { fmt } from './Player'

/** Background music of the clip: the user's own file, ducked under speech by the transcript. */
export function MusicPanel() {
  const { t } = useTranslation()
  const { view, doc, uploadMusic, setMusic, applyMusicToAll } = useEditorStore()
  const [applied, setApplied] = useState(false)
  if (!view || !doc) return null
  const music = doc.edit.music ?? null
  const k = (key: string, opts: Record<string, string | number> = {}) => t(`editor.music.${key}`, opts)
  const pick = () => void window.streamcut?.pickAssetFile('music').then((path) => path && void uploadMusic(path))
  const length = view.music_length ?? 0

  return (
    <Card className="flex flex-col gap-3 p-4" data-testid="music-panel">
      <CardTitle>{k('title')}</CardTitle>
      {!music ? (
        <>
          <p className="text-xs text-muted">{k('hint')}</p>
          <Button size="sm" variant="secondary" onClick={pick}>
            <Music className="size-3.5" aria-hidden />
            {k('add')}
          </Button>
        </>
      ) : (
        <div className="flex flex-col gap-3 text-sm">
          <p className="num text-xs text-muted" data-testid="music-track">
            {k('track', { length: length ? fmt(length) : '—' })}
          </p>
          <label className="flex flex-col gap-1">
            <span className="flex justify-between text-xs text-muted">
              {k('volume')}<span className="num">{Math.round(music.volume * 100)} %</span>
            </span>
            <input type="range" min={0} max={1} step={0.01} value={music.volume} aria-label={k('volume')}
              onChange={(e) => setMusic({ volume: Number(e.target.value) }, 'music-volume')} />
          </label>
          <label className="flex flex-col gap-1">
            <span className="flex justify-between text-xs text-muted">
              {k('duck')}<span className="num">{music.duck_db.toFixed(0)} {k('db')}</span>
            </span>
            <input type="range" min={-30} max={0} step={1} value={music.duck_db} aria-label={k('duck')}
              onChange={(e) => setMusic({ duck_db: Number(e.target.value) }, 'music-duck')} />
          </label>
          {length > 1 && (
            <label className="flex flex-col gap-1">
              <span className="flex justify-between text-xs text-muted">
                {k('offset')}<span className="num">{fmt(music.offset)}</span>
              </span>
              <input type="range" min={0} max={Math.max(0, length - 1)} step={0.5} value={Math.min(music.offset, length)}
                aria-label={k('offset')} onChange={(e) => setMusic({ offset: Number(e.target.value) }, 'music-offset')} />
            </label>
          )}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="ghost" onClick={pick}>
              <RefreshCw className="size-3.5" aria-hidden />
              {k('replace')}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setMusic(null)}>
              <Trash2 className="size-3.5" aria-hidden />
              {k('remove')}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => void applyMusicToAll().then(setApplied)}>
              <Copy className="size-3.5" aria-hidden />
              {k('applyAll')}
            </Button>
          </div>
          {applied && <p className="text-xs text-success" data-testid="music-applied">{k('applied')}</p>}
        </div>
      )}
    </Card>
  )
}
