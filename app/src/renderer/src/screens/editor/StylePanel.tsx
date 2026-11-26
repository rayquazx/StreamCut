import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { RotateCcw } from 'lucide-react'
import type { StyleOverrides, SubtitleStyle } from '@streamcut/shared'
import { Button, Card, CardTitle, cn } from '../../components/ui'
import { useEditorStore } from '../../store/editor'
import { useEngineStore } from '../../store/engine'

let fontsRegistered: Promise<void> | null = null

/** Register the bundled fonts for the CSS samples on the style cards (the player uses libass). */
function useBundledFonts(): boolean {
  const client = useEngineStore((s) => s.client)
  const [ready, setReady] = useState(false)
  useEffect(() => {
    if (!client || typeof FontFace === 'undefined') return
    fontsRegistered ??= client
      .listFonts()
      .then(async (fonts) => {
        await Promise.all(
          fonts.map(async (f) => {
            const face = new FontFace(f.name, `url(${client.fontUrl(f.file)})`)
            document.fonts.add(await face.load())
          }),
        )
      })
      .catch(() => {
        fontsRegistered = null
      })
    void fontsRegistered.then(() => setReady(true))
  }, [client])
  return ready
}

function sampleStyle(s: SubtitleStyle): React.CSSProperties {
  const outline = s.outline ? `0 0 ${s.glow ? 6 : 0}px ${s.outline_color}` : ''
  const stroke = s.outline && !s.box ? Math.max(1, s.outline / 6) : 0
  return {
    fontFamily: `'${s.font}', sans-serif`,
    fontWeight: s.bold ? 700 : undefined,
    color: s.color,
    textTransform: s.uppercase ? 'uppercase' : undefined,
    WebkitTextStroke: stroke ? `${stroke}px ${s.outline_color}` : undefined,
    paintOrder: 'stroke fill',
    textShadow: [outline, s.shadow ? `2px 2px 0 ${s.shadow_color}` : ''].filter(Boolean).join(', ') || undefined,
    background: s.box ? s.box_color : undefined,
    padding: s.box ? '0 6px' : undefined,
    borderRadius: s.box ? 4 : undefined,
  }
}

export function StylePanel() {
  const { t } = useTranslation()
  const fontsReady = useBundledFonts()
  const { view, doc, styles, apply, resetCues } = useEditorStore()
  if (!view || !doc) return null
  const current = view.style
  const activeId = doc.edit.style_id ?? current.id
  const ov = doc.edit.style ?? {}
  const setOv = (patch: Partial<StyleOverrides>, key?: string) =>
    apply((d) => ({ ...d, edit: { ...d.edit, style: { ...(d.edit.style ?? {}), ...patch } } }), key)
  const pick = (id: string) => apply((d) => ({ ...d, edit: { ...d.edit, style_id: id, style: {} } }))
  const k = (key: string, opts: Record<string, string | number> = {}) => t(`editor.style.${key}`, opts)
  const wpl = ov.words_per_line ?? current.words_per_line

  return (
    <Card className="flex flex-col gap-4 p-4">
      <CardTitle>{k('title')}</CardTitle>
      <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label={k('title')} data-fonts-ready={fontsReady}>
        {styles.map((s) => (
          <button key={s.id} type="button" role="radio" aria-checked={activeId === s.id} onClick={() => pick(s.id)}
            className={cn('flex h-16 flex-col items-center justify-center gap-1 rounded-xl border bg-[#1d1d26] px-1 transition',
              activeId === s.id ? 'border-accent ring-1 ring-accent' : 'border-border hover:border-white/30')}>
            <span className="max-w-full truncate text-base leading-tight" style={sampleStyle(s)}>
              {k('sample')} <span style={{ color: s.accent_color }}>{k('sampleAccent')}</span>
            </span>
            <span className="text-[10px] text-subtle">{s.name}</span>
          </button>
        ))}
      </div>

      <div className="flex flex-col gap-3 text-sm">
        <label className="flex flex-col gap-1">
          <span className="flex justify-between text-xs text-muted">{k('size')}<span className="num">{(ov.size ?? current.size).toFixed(1)} %</span></span>
          <input type="range" min={3} max={10} step={0.1} value={ov.size ?? current.size} aria-label={k('size')}
            onChange={(e) => setOv({ size: Number(e.target.value) }, 'style-size')} />
        </label>
        <div className="flex items-center gap-4">
          <label className="flex items-center gap-2 text-xs text-muted">
            <input type="color" value={ov.color ?? current.color} aria-label={k('color')} onChange={(e) => setOv({ color: e.target.value.toUpperCase() }, 'style-color')} />
            {k('color')}
          </label>
          <label className="flex items-center gap-2 text-xs text-muted">
            <input type="color" value={ov.accent_color ?? current.accent_color} aria-label={k('accent')}
              onChange={(e) => setOv({ accent_color: e.target.value.toUpperCase() }, 'style-accent')} />
            {k('accent')}
          </label>
          <label className="ml-auto flex items-center gap-2 text-xs text-muted">
            <input type="checkbox" checked={ov.uppercase ?? current.uppercase} onChange={(e) => setOv({ uppercase: e.target.checked })} />
            {k('caps')}
          </label>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs text-muted">{k('wordsPerLine')}</span>
          <div role="radiogroup" aria-label={k('wordsPerLine')} className="flex gap-1 rounded-ctl border border-border bg-bg p-1">
            {[2, 3, 4].map((n) => (
              <button key={n} type="button" role="radio" aria-checked={wpl === n} onClick={() => setOv({ words_per_line: n })}
                className={cn('num rounded-lg px-2.5 py-0.5 text-xs', wpl === n ? 'bg-surface-3 text-fg' : 'text-muted hover:text-fg')}>
                {n}
              </button>
            ))}
          </div>
        </div>
        <Button size="sm" variant="ghost" onClick={resetCues} disabled={doc.edit.cues == null}>
          <RotateCcw className="size-3.5" aria-hidden />
          {k('resetText')}
        </Button>
      </div>
    </Card>
  )
}
