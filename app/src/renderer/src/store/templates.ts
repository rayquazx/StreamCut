// Look templates: save the current clip's look, apply a saved one to this clip or the whole batch, undo.
import { create } from 'zustand'
import type { LookTemplate, TemplateApplied } from '@streamcut/shared'
import { notifyError } from '../lib/notify'
import { useCompositionStore } from './composition'
import { useEditorStore } from './editor'
import { useEngineStore } from './engine'

export const TEMPLATE_PARTS = ['layout', 'subtitles', 'overlays', 'music'] as const
export type TemplatePart = (typeof TEMPLATE_PARTS)[number]

interface LastApply {
  projectId: string
  momentId: string | null
  template: string
  result: TemplateApplied
}

interface TemplatesStore {
  items: LookTemplate[]
  loaded: boolean
  busy: boolean
  last: LastApply | null
  load(): Promise<void>
  save(projectId: string, momentId: string, name: string, parts: TemplatePart[]): Promise<LookTemplate | null>
  remove(id: string): Promise<void>
  apply(projectId: string, templateId: string, scope: 'clip' | 'selected', momentId: string): Promise<TemplateApplied | null>
  undo(): Promise<void>
}

const client = () => useEngineStore.getState().client

/** Pending debounced saves first (they would write the old look back), then reload what is open. */
async function flushOpen(): Promise<void> {
  await Promise.all([useCompositionStore.getState().flush(), useEditorStore.getState().flush()])
}

async function reloadOpen(projectId: string): Promise<void> {
  const comp = useCompositionStore.getState()
  if (comp.projectId === projectId && comp.momentId) await comp.load(comp.momentId)
  const ed = useEditorStore.getState()
  if (ed.projectId === projectId && ed.momentId) await ed.load(ed.momentId)
}

export const useTemplatesStore = create<TemplatesStore>((set, get) => ({
  items: [],
  loaded: false,
  busy: false,
  last: null,

  load: async () => {
    const c = client()
    if (!c) return
    try {
      set({ items: await c.listTemplates(), loaded: true })
    } catch (err) {
      notifyError(err, 'templates.load', { once: 'templates.load' })
    }
  },

  save: async (projectId, momentId, name, parts) => {
    const c = client()
    if (!c || get().busy) return null
    set({ busy: true })
    try {
      await flushOpen()
      const t = await c.createTemplate({ project_id: projectId, moment_id: momentId, name: name.trim(), parts })
      set((s) => ({ items: [...s.items, t] }))
      return t
    } catch (err) {
      notifyError(err, 'templates.save')
      return null
    } finally {
      set({ busy: false })
    }
  },

  remove: async (id) => {
    const c = client()
    if (!c) return
    try {
      set({ items: await c.deleteTemplate(id) })
    } catch (err) {
      notifyError(err, 'templates.remove')
    }
  },

  apply: async (projectId, templateId, scope, momentId) => {
    const c = client()
    if (!c || get().busy) return null
    set({ busy: true })
    try {
      await flushOpen()
      const result = await c.applyTemplate(projectId, templateId, scope, scope === 'clip' ? momentId : undefined)
      set({ last: { projectId, momentId: scope === 'clip' ? momentId : null, template: templateId, result } })
      await reloadOpen(projectId)
      return result
    } catch (err) {
      notifyError(err, 'templates.apply')
      return null
    } finally {
      set({ busy: false })
    }
  },

  undo: async () => {
    const c = client()
    const last = get().last
    if (!c || !last) return
    set({ busy: true })
    try {
      await flushOpen()
      await c.restoreTemplate(last.projectId, last.result.undo)
      set({ last: null })
      await reloadOpen(last.projectId)
    } catch (err) {
      notifyError(err, 'templates.undo')
    } finally {
      set({ busy: false })
    }
  },
}))
