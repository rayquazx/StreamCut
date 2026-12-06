import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { RotateCcw, Save, X } from 'lucide-react'
import type { FontInfo, StyleOverrides, SubtitleStyle } from '@streamcut/shared'
import { Button, Card, CardTitle, cn } from '../../components/ui'
import { useEditorStore } from '../../store/editor'
import { useEngineStore } from '../../store/engine'
import { logWarn } from '../../lib/notify'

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

const ANIMATIONS = ['none', 'karaoke', 'highlight', 'pop', 'word', 'bounce'] as const

function Segmented<T extends string | number>({ label, value, options, onPick }: {
  label: string; value: T; options: readonly T[]; onPick: (v: T) => void
}) {
  return (
    <div className="flex items-center justify-between gap-2">
      <span className="text-xs text-muted">{label}</span>
      <div role="radiogroup" aria-label={label} className="flex gap-1 rounded-ctl border border-border bg-bg p-1">
        {options.map((n) => (
          <button key={n} type="button" role="radio" aria-checked={value === n} onClick={() => onPick(n)}
            className={cn('num rounded-lg px-2.5 py-0.5 text-xs', value === n ? 'bg-surface-3 text-fg' : 'text-muted hover:text-fg')}>
            {n}
          </button>
        ))}
      </div>
    </div>
  )
}

export function StylePanel() {
  const { t } = useTranslation()
  const fontsReady = useBundledFonts()
  const client = useEngineStore((s) => s.client)
  const { view, doc, styles, apply, resetCues, saveStylePreset, deleteStylePreset } = useEditorStore()
  const [fonts, setFonts] = useState<FontInfo[]>([])
  const [presetName, setPresetName] = useState<string | null>(null)
  useEffect(() => {
    if (!client) return
    client.listFonts().then(setFonts, (err: unknown) => logWarn('editor.style', 'font list failed', err))
  }, [client])
  if (!view || !doc) return null
  const current = view.style
  const activeId = doc.edit.style_id ?? current.id
  const ov = doc.edit.style ?? {}
  const setOv = (patch: Partial<StyleOverrides>, key?: string) =>
    apply((d) => ({ ...d, edit: { ...d.edit, style: { ...(d.edit.style ?? {}), ...patch } } }), key)
  const pick = (id: string) => apply((d) => ({ ...d, edit: { ...d.edit, style_id: id, style: {} } }))
  const k = (key: string, opts: Record<string, string | number> = {}) => t(`editor.style.${key}`, opts)
  const val = <K extends keyof StyleOverrides & keyof SubtitleStyle>(key: K) =>
    (ov[key] ?? current[key]) as NonNullable<SubtitleStyle[K]>
  const builtins = styles.filter((s) => !s.user)
  const mine = styles.filter((s) => s.user)
  const fontNames = fonts.map((f) => f.name)
  const font = val('font')
  const savePreset = () => {
    const name = (presetName ?? '').trim()
    if (!name) return
    setPresetName(null)
    void saveStylePreset(name)
  }

  const card = (s: SubtitleStyle) => (
    <button key={s.id} type="button" role="radio" aria-checked={activeId === s.id} onClick={() => pick(s.id)}
      className={cn('flex h-16 w-full flex-col items-center justify-center gap-1 rounded-xl border bg-[#1d1d26] px-1 transition',
        activeId === s.id ? 'border-accent ring-1 ring-accent' : 'border-border hover:border-white/30')}>
      <span className="max-w-full truncate text-base leading-tight" style={sampleStyle(s)}>
        {k('sample')} <span style={{ color: s.accent_color }}>{k('sampleAccent')}</span>
      </span>
      <span className="max-w-full truncate text-[10px] text-subtle">{s.name}</span>
    </button>
  )

  return (
    <Card className="flex flex-col gap-4 p-4">
      <CardTitle>{k('title')}</CardTitle>
      <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label={k('title')} data-fonts-ready={fontsReady}>
        {builtins.map(card)}
      </div>
      {mine.length > 0 && (
        <div className="flex flex-col gap-2" data-testid="my-presets">
          <span className="text-xs text-muted">{k('mine')}</span>
          <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label={k('mine')}>
            {mine.map((s) => (
              <div key={s.id} className="group relative">
                {card(s)}
                <button type="button" aria-label={k('deletePreset', { name: s.name })} onClick={() => void deleteStylePreset(s.id)}
                  className="absolute right-1 top-1 rounded-md p-0.5 text-subtle opacity-0 hover:text-danger group-hover:opacity-100 focus:opacity-100">
                  <X className="size-3.5" aria-hidden />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="flex flex-col gap-3 text-sm">
        <label className="flex items-center justify-between gap-2 text-xs text-muted">
          {k('font')}
          <select className="max-w-[60%] rounded-ctl border border-border bg-bg px-2 py-1 text-xs text-fg" value={font}
            aria-label={k('font')} onChange={(e) => setOv({ font: e.target.value, bold: false })}>
            {!fontNames.includes(font) && <option value={font}>{font}</option>}
            {fontNames.map((n) => <option key={n} value={n} style={{ fontFamily: `'${n}'` }}>{n}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="flex justify-between text-xs text-muted">{k('size')}<span className="num">{val('size').toFixed(1)} %</span></span>
          <input type="range" min={3} max={10} step={0.1} value={val('size')} aria-label={k('size')}
            onChange={(e) => setOv({ size: Number(e.target.value) }, 'style-size')} />
        </label>
        <div className="flex items-center gap-4">
          <label className="flex items-center gap-2 text-xs text-muted">
            <input type="color" value={val('color')} aria-label={k('color')} onChange={(e) => setOv({ color: e.target.value.toUpperCase() }, 'style-color')} />
            {k('color')}
          </label>
          <label className="flex items-center gap-2 text-xs text-muted">
            <input type="color" value={val('accent_color')} aria-label={k('accent')}
              onChange={(e) => setOv({ accent_color: e.target.value.toUpperCase() }, 'style-accent')} />
            {k('accent')}
          </label>
          <label className="ml-auto flex items-center gap-2 text-xs text-muted">
            <input type="checkbox" checked={val('uppercase')} onChange={(e) => setOv({ uppercase: e.target.checked })} />
            {k('caps')}
          </label>
        </div>
        <div className="flex items-center gap-2">
          <input type="color" value={val('outline_color')} aria-label={k('outlineColor')}
            onChange={(e) => setOv({ outline_color: e.target.value.toUpperCase() }, 'style-outline-color')} />
          <label className="flex flex-1 flex-col gap-1">
            <span className="flex justify-between text-xs text-muted">{k('outline')}<span className="num">{val('outline').toFixed(0)}</span></span>
            <input type="range" min={0} max={20} step={1} value={val('outline')} aria-label={k('outline')}
              onChange={(e) => setOv({ outline: Number(e.target.value) }, 'style-outline')} />
          </label>
        </div>
        <div className="flex items-center gap-2">
          <input type="color" value={val('shadow_color')} aria-label={k('shadowColor')}
            onChange={(e) => setOv({ shadow_color: e.target.value.toUpperCase() }, 'style-shadow-color')} />
          <label className="flex flex-1 flex-col gap-1">
            <span className="flex justify-between text-xs text-muted">{k('shadow')}<span className="num">{val('shadow').toFixed(0)}</span></span>
            <input type="range" min={0} max={20} step={1} value={val('shadow')} aria-label={k('shadow')}
              onChange={(e) => setOv({ shadow: Number(e.target.value) }, 'style-shadow')} />
          </label>
        </div>
        <label className="flex items-center justify-between gap-2 text-xs text-muted">
          {k('animation')}
          <select className="rounded-ctl border border-border bg-bg px-2 py-1 text-xs text-fg" value={val('animation')}
            aria-label={k('animation')} onChange={(e) => setOv({ animation: e.target.value as SubtitleStyle['animation'] })}>
            {ANIMATIONS.map((a) => <option key={a} value={a}>{k(`anim.${a}`)}</option>)}
          </select>
        </label>
        <Segmented label={k('wordsPerLine')} value={val('words_per_line')} options={[2, 3, 4, 5] as const}
          onPick={(n) => setOv({ words_per_line: n })} />
        <Segmented label={k('lines')} value={val('max_lines')} options={[1, 2] as const} onPick={(n) => setOv({ max_lines: n })} />

        {presetName === null ? (
          <Button size="sm" variant="secondary" onClick={() => setPresetName(current.name)}>
            <Save className="size-3.5" aria-hidden />
            {k('savePreset')}
          </Button>
        ) : (
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); savePreset() }}>
            <input autoFocus maxLength={40} value={presetName} aria-label={k('presetName')} onChange={(e) => setPresetName(e.target.value)}
              className="min-w-0 flex-1 rounded-ctl border border-border bg-bg px-2 py-1 text-xs" />
            <Button size="sm" type="submit" disabled={!presetName.trim()}>{k('save')}</Button>
            <Button size="sm" variant="ghost" type="button" onClick={() => setPresetName(null)}>{k('cancel')}</Button>
          </form>
        )}
        <Button size="sm" variant="ghost" onClick={resetCues} disabled={doc.edit.cues == null}>
          <RotateCcw className="size-3.5" aria-hidden />
          {k('resetText')}
        </Button>
      </div>
    </Card>
  )
}
