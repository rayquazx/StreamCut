import { useEffect, useMemo, useState, type PointerEvent } from 'react'
import { useStore } from 'zustand'
import { useTranslation } from 'react-i18next'
import type { AssetImport, ClipComposition, CompositionPreview, FrameSize, Moment } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import { Button } from '../../components/ui'
import { timecode } from '../../lib/analysis'
import { useEngineStore } from '../../store/engine'
import { useMomentsStore } from '../../store/moments'
import { useProjectStore } from '../../store/project'
import { useNavigation } from '../../store/navigation'
import { Choice, Field, NumberField, Upload } from './Controls'
import { compositionSession, initialClip, portrait } from './state'
import './composition.css'

const formats = { '9:16': portrait, '1:1': { width: 1080, height: 1080 }, '16:9': { width: 1920, height: 1080 } }
type Layer = 'subtitle' | 'banner'
type Point = { x: number; y: number }
const clamp = (n: number, max = 100) => Math.min(max, Math.max(0, n))

export function CompositionScreen() {
  const { t } = useTranslation()
  const go = useNavigation(s => s.go)
  const project = useProjectStore(s => s.current)
  const client = useEngineStore(s => s.client)
  const moments = useMomentsStore(s => s.moments)
  const owner = useMomentsStore(s => s.projectId)
  const clips = owner === project?.id ? moments.filter(m => m.selected) : []
  if (!client || !project || !clips.length) return <section className="p-8"><h2>{t('screens.composition.title')}</h2>
    <p className="my-4">{t('composition.empty')}</p><Button onClick={() => go('moments')}>{t('composition.back')}</Button></section>
  return <Workspace key={project.id} id={project.id} client={client} clips={clips} />
}

function Workspace({ id, client, clips }: { id: string; client: EngineClient; clips: Moment[] }) {
  const { t } = useTranslation()
  const tr = (key: string) => t('composition.' + key)
  const go = useNavigation(s => s.go)
  const session = useMemo(() => compositionSession(id, client), [id, client])
  const { data, assets, saving, failed } = useStore(session.store)
  useEffect(() => { void session.load() }, [session])
  const [chosen, choose] = useState(clips[0].id)
  const moment = clips.find(m => m.id === chosen) ?? clips[0]
  const clip = data?.clips?.[moment.id] ?? initialClip
  const frame = data?.frame ?? portrait
  const [custom, setCustom] = useState(false)
  const format = Object.entries(formats).find(([, f]) => f.width === frame.width && f.height === frame.height)?.[0]
  const [layer, setLayer] = useState<Layer>('subtitle')
  const [margin, setMargin] = useState(24)
  const [seek, setSeek] = useState<{ id: string; time: number } | null>(null)
  const time = seek?.id === moment.id ? seek.time : moment.start
  const [result, setResult] = useState<{ id: string; preview: CompositionPreview } | null>(null)
  const [previewError, setPreviewError] = useState(false)
  const [retry, setRetry] = useState(0)
  const [importError, setImportError] = useState(false)
  const [drag, setDrag] = useState<{ id: string; layer: Layer; pos: Point; dx: number; dy: number } | null>(null)
  const bannerId = clip.banner_id ?? data?.default_banner_id
  const preview = result?.id === moment.id ? result.preview : null

  useEffect(() => {
    if (!data) return
    const abort = new AbortController()
    const timer = setTimeout(() => {
      setPreviewError(false)
      void client.preview(id, { moment_id: moment.id, time, frame, clip, banner_id: bannerId }, abort.signal)
        .then(p => { if (!abort.signal.aborted) setResult({ id: moment.id, preview: p }) })
        .catch(() => {
          if (!abort.signal.aborted) {
            setPreviewError(true)
            setResult(null)
          }
        })
    }, 70)
    return () => { clearTimeout(timer); abort.abort() }
  }, [client, id, moment.id, time, frame, clip, bannerId, data, retry])

  function edit(patch: Partial<ClipComposition>) {
    const current = session.store.getState().data?.clips?.[moment.id] ?? initialClip
    session.change({ clips: { [moment.id]: { ...current, ...patch } } })
  }
  async function upload(file: File, kind: AssetImport['kind'], assign: (id: string) => void) {
    try {
      setImportError(false)
      const path = window.streamcut?.getPathForFile(file)
      if (!path) throw new Error('No local path')
      const asset = await client.importAsset(id, { kind, path })
      session.store.setState(s => ({ assets: [...s.assets, asset] }))
      assign(asset.id)
    } catch { setImportError(true) }
  }
  function assetSelect(kind: AssetImport['kind'], value: string, title: string, fallback: string,
                       assign: (id: string) => void, extra?: React.ReactNode) {
    return <><Field title={tr(title)}><select value={value} onChange={e => assign(e.target.value)}>
      <option value={kind === 'background' ? 'black' : ''}>{tr(fallback)}</option>{extra}
      {assets.filter(a => a.kind === kind).map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
    </select></Field><Upload label={tr(kind === 'video' ? 'addVideo' : kind === 'banner' ? 'addBanner' : 'addImage')}
      accept={kind === 'video' ? '.mp4,.mov,.mkv,.avi,.webm' : kind === 'banner' ? '.png' : '.png,.jpg,.jpeg,.webp'}
      onFile={file => void upload(file, kind, assign)} /></>
  }
  const position = (name: Layer) => drag?.id === moment.id && drag.layer === name ? drag.pos : clip[name] ?? initialClip[name]!
  const pos = position(layer)
  const bannerAsset = assets.find(a => a.id === bannerId)
  const aspect = bannerAsset ? bannerAsset.height * frame.width / (bannerAsset.width * frame.height) : 1
  const bw = Math.min(28, 30 / aspect)
  const size = (name: Layer) => name === 'banner' ? { w: bw, h: bw * aspect } : { w: 70, h: 10 }
  function move(name: Layer, x: number, y: number) {
    edit({ [name]: { x: clamp(x), y: clamp(y) } })
  }
  function pointerPos(e: PointerEvent<HTMLButtonElement>) {
    const r = e.currentTarget.parentElement!.getBoundingClientRect()
    return { x: (e.clientX-r.left)*100/r.width, y: (e.clientY-r.top)*100/r.height }
  }
  function overlay(name: Layer) {
    const p = position(name)
    const s = size(name)
    return <button type="button" className={'composition-layer ' + (layer === name ? 'active' : '')}
      aria-label={tr(name)} onFocus={() => setLayer(name)}
      style={{ left: p.x+'%', top:p.y+'%', width:s.w+'%', height:s.h+'%' }}
      onPointerDown={e => {
        e.currentTarget.setPointerCapture(e.pointerId)
        const mouse = pointerPos(e)
        setLayer(name); setDrag({ id: moment.id, layer:name, pos:p, dx:mouse.x-p.x, dy:mouse.y-p.y })
      }}
      onPointerMove={e => {
        if (!drag || !e.currentTarget.hasPointerCapture(e.pointerId)) return
        const mouse = pointerPos(e)
        setDrag({ ...drag, pos: { x:clamp(mouse.x-drag.dx), y:clamp(mouse.y-drag.dy) } })
      }}
      onPointerCancel={() => setDrag(null)}
      onPointerUp={e => {
        if (!drag) return
        const mouse = pointerPos(e)
        move(name, mouse.x-drag.dx, mouse.y-drag.dy); setDrag(null)
      }}>
      {name === 'banner' && bannerId ? <img draggable={false} alt="" src={client.assetUrl(id,bannerId)} /> :
        <span>{preview?.caption || tr('subtitlePlaceholder')}</span>}
    </button>
  }
  function align(side: string) {
    const { w,h } = size(layer)
    const mx = margin*100/frame.width, my = margin*100/frame.height
    const x = { left:mx, right:100-w-mx, center:(100-w)/2 }[side] ?? pos.x
    const y = { top:my, bottom:100-h-my, middle:(100-h)/2 }[side] ?? pos.y
    move(layer,x,y)
  }
  if (!data) return <div className="p-8">{tr(failed ? 'loadError' : 'loading')}
    {failed && <Button onClick={() => void session.load()}>{tr('retry')}</Button>}</div>

  return <section className="composition-screen">
    <header><div><Button size="sm" onClick={() => go('moments')}>{tr('back')}</Button>
      <h2>{t('screens.composition.title')}</h2></div>
      <Button variant="primary" disabled={saving || failed} onClick={() => go('editor')}>{t('composition.editor',{count:clips.length})}</Button></header>
    {(failed || importError) && <div role="alert">{tr(failed ? 'saveError' : 'importError')}
      {failed && <Button onClick={() => session.change({})}>{tr('retry')}</Button>}</div>}
    <div className="composition-workspace">
      <aside><section><h3>{tr('format')}</h3>
        <Choice options={['9:16','1:1','16:9','custom'] as const} value={custom || !format ? 'custom' : format}
          labels={v => v === 'custom' ? tr(v) : v} onChange={v => {
            setCustom(v === 'custom'); if (v in formats) session.change({frame:formats[v as keyof typeof formats]})
          }} />
        {(custom || !format) && <div className="composition-pair">{(['width','height'] as const).map(k =>
          <NumberField key={k} title={tr(k)} min={64} max={8192} value={frame[k]}
            commit={v => session.change({frame:{...frame,[k]:v} as FrameSize})} />)}</div>}</section>
      <section><h3>{tr('layout')}</h3><div className="composition-layouts">{(['clean','split','pip'] as const).map(v =>
        <button key={v} aria-pressed={clip.layout===v} onClick={() => edit({layout:v})}><i className={'diagram '+v}/>{tr(v)}</button>)}</div>
        {clip.layout !== 'clean' && <>
          {assetSelect('video',clip.second_id ?? '', 'second','face',v => edit({second_id:v || null}))}
          <Field title={tr(clip.layout==='split'?'ratio':'size')}><input type="range" min={clip.layout==='split'?20:15}
            max={clip.layout==='split'?80:60} value={Math.round((clip.layout==='split'?clip.ratio:clip.pip_size)*100)}
            onChange={e => edit({[clip.layout==='split'?'ratio':'pip_size']:Number(e.target.value)/100})}/></Field>
          {clip.layout==='pip' && <Field title={tr('corner')}><select value={clip.corner} onChange={e=>edit({corner:e.target.value as ClipComposition['corner']})}>
            {['tl','tr','bl','br'].map(v=><option key={v} value={v}>{tr(v)}</option>)}</select></Field>}</>}
      </section><section>{assetSelect('background',clip.background,'background','black',background=>edit({background}),<option value="plum">{tr('plum')}</option>)}</section>
      <section>{assetSelect('banner',data.default_banner_id ?? '', 'defaultBanner','none',v=>session.change({default_banner_id:v || null}))}
        <p className="rounded-ctl bg-surface-2 p-2 text-xs text-muted">{tr('rights')}</p></section></aside>
      <div className="composition-stage"><div className="composition-canvas">
        <div className="composition-frame" style={{aspectRatio:frame.width+'/'+frame.height,
          width:'min(100cqw, '+(100*frame.width/frame.height)+'cqh)'}}>
          {preview && <img className="absolute inset-0 size-full" src={preview.image} alt={tr('preview')} />}
          {preview?.face && <div className="face-box" style={rectStyle(preview.face)}>
            <span>{t('composition.confidence',{score:preview.face.confidence.toFixed(1)})}</span></div>}
          {clip.show_zones && preview?.zones.map((r,i)=><div key={i} className="safe-zone" style={rectStyle(r)} />)}
          {clip.show_banner && bannerId && overlay('banner')}{clip.show_subtitle && overlay('subtitle')}
        </div></div>
        {previewError && <button onClick={()=>setRetry(v=>v+1)}>{tr('previewError')} · {tr('retry')}</button>}
        <div className="composition-playhead"><span className="num">{timecode(time)}</span><input aria-label={tr('time')} type="range"
          min={moment.start} max={moment.end} step={0.1} value={time} onChange={e=>setSeek({id:moment.id,time:Number(e.target.value)})}/></div>
        <Choice options={['tiktok','reels','shorts'] as const} value={clip.platform} onChange={platform=>edit({platform})}/>
        <nav aria-label={tr('clips')}>{clips.map((m,i)=><button key={m.id} title={m.title} aria-pressed={moment.id===m.id}
          onClick={()=>{choose(m.id);setDrag(null)}}><img alt="" src={client.momentThumbUrl(id,m.id)}/><span>{i+1} · {timecode(m.start)}</span></button>)}</nav>
      </div>
      <aside>{preview?.warning && <p role="status" className="sticky top-0 z-10 mt-3 rounded-ctl border border-warning/50 bg-surface p-2 text-xs text-warning">{tr('warning')}</p>}
        <section><h3>{tr('overlays')}</h3>{(['subtitle','banner','zones'] as const).map(k=><label className="toggle" key={k}>
        {tr(k)}<input type="checkbox" checked={clip['show_'+k as 'show_subtitle']} onChange={e=>edit({['show_'+k]:e.target.checked})}/></label>)}</section>
        <section><h3>{tr('selected')}</h3><Choice options={['subtitle','banner'] as const} value={layer} onChange={setLayer}/>
          <div className="composition-pair">{(['x','y'] as const).map(k=>{
            const dim=k==='x'?frame.width:frame.height
            return <NumberField key={moment.id+layer+k} title={tr(k)} min={0} max={dim} value={pos[k]*dim/100}
              commit={v=>edit({[layer]:{...pos,[k]:v*100/dim}})}/>
          })}</div><NumberField title={tr('margin')} min={0} max={Math.min(frame.width,frame.height)} value={margin} commit={setMargin}/>
          <div className="composition-align">{['left','center','right','top','middle','bottom'].map(v=>
            <button key={v} onClick={()=>align(v)}>{tr(v)}</button>)}</div></section>
        <section>{assetSelect('banner',clip.banner_id ?? '', 'override','inherit',v=>edit({banner_id:v || null}))}
          <p className="rounded-ctl bg-surface-2 p-2 text-xs text-muted">{tr('rights')}</p></section>
      </aside>
    </div></section>
}

function rectStyle(r: {x:number;y:number;width:number;height:number}) {
  return {left:r.x+'%',top:r.y+'%',width:r.width+'%',height:r.height+'%'}
}
