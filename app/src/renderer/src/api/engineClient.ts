// Typed REST client for the engine. Types come from the shared contract.
import {
  ENGINE_TOKEN_HEADER,
  type CreateFromUrlRequest,
  type BatchRequest,
  type BatchResponse,
  type ChannelVods,
  type WatchCheckResult,
  type WatchedChannel,
  type WatchedChannelCreate,
  type WatchedChannelPatch,
  type WatchView,
  type LibraryPage,
  type ApprovedSummary,
  type ClipPosts,
  type LookTemplate,
  type Compilation,
  type CompilationPick,
  type CompilationPicked,
  type CompilationRequest,
  type TemplateApplied,
  type TemplateCreate,
  type TemplateUndo,
  type PostPut,
  type PostsGenerate,
  type LibraryQuery,
  type DemoTaskRequest,
  type ErrorResponse,
  type HealthResponse,
  type AnalysisStatus,
  type Background,
  type BannerInfo,
  type BannerRemoval,
  type BannerSnapshot,
  type LibraryBanner,
  type BatchComposition,
  type ClipComposition,
  type ClipCompositionView,
  type ClipEditPut,
  type ClipEditView,
  type MusicInfo,
  type EmojiInfo,
  type SubtitlePresetCreate,
  type ClipTracks,
  type AppSettings,
  type EncoderInfo,
  type ExportPreset,
  type ExportSettings,
  type ExportState,
  type SettingsView,
  type SystemSnapshot,
  type CacheInfo,
  type GpuView,
  type AiDeviceStatus,
  type LlmCheckResult,
  type LlmStatus,
  type MoveRequest,
  type UpdateInfo,
  type FontInfo,
  type SubtitleStyle,
  type SafeZonesConfig,
  type LinkInfo,
  type ModelInfo,
  type Moment,
  type MomentPatch,
  type MomentsResponse,
  type StreamerProfile,
  type ManualMomentCreate,
  type LabelsExportResult,
  type StreamerProfileUpdate,
  type RescoreRequest,
  type WhisperModelName,
  type Project,
  type ProjectTaskResponse,
  type TaskInfo,
  type ToolsStatus,
} from '@streamcut/shared'

export type ErrorParams = Record<string, string | number>

export class EngineApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
    readonly params: ErrorParams = {},
  ) {
    super(message)
  }
}

export interface EngineClient {
  health(): Promise<HealthResponse>
  listTasks(): Promise<TaskInfo[]>
  startDemoTask(req?: Partial<DemoTaskRequest>): Promise<TaskInfo>
  cancelTask(id: string): Promise<TaskInfo>
  /** Move a queued job one place up. */
  promoteTask(id: string): Promise<TaskInfo>
  probeLink(url: string): Promise<LinkInfo>
  listProjects(): Promise<Project[]>
  getProject(id: string): Promise<Project>
  createProjectFromUrl(req: CreateFromUrlRequest): Promise<ProjectTaskResponse>
  createProjectFromFile(path: string, autoAnalyze?: boolean): Promise<ProjectTaskResponse>
  /** A channel's latest past broadcasts (nothing downloaded); imported ones carry their project id. */
  listChannelVods(url: string, limit: number): Promise<ChannelVods>
  /** Channel watcher: favourite channels checked for new VODs while the app runs. */
  listWatchedChannels(): Promise<WatchView>
  addWatchedChannel(req: Pick<WatchedChannelCreate, 'url'> & Partial<WatchedChannelCreate>): Promise<WatchCheckResult>
  patchWatchedChannel(id: string, patch: Partial<WatchedChannelPatch>): Promise<WatchedChannel>
  removeWatchedChannel(id: string): Promise<unknown>
  checkChannel(id: string): Promise<WatchCheckResult>
  checkAllChannels(): Promise<WatchCheckResult[]>
  /** Every clip of every project, searchable by words said in it (SQLite FTS index in the engine). */
  searchLibrary(query: Partial<LibraryQuery>): Promise<LibraryPage>
  rebuildLibrary(): Promise<LibraryPage>
  /** One project per link, queued in order; VODs that already have a project are skipped. */
  queueBatch(req: Pick<BatchRequest, 'urls'> & Partial<BatchRequest>): Promise<BatchResponse>
  retryProject(id: string): Promise<ProjectTaskResponse>
  /** Fast mode -> regular: the whole video in the chosen quality (task ref `video:<id>`). */
  downloadFullVideo(id: string): Promise<TaskInfo>
  /** URL for <img src>: token goes in the query because images cannot send headers. */
  posterUrl(id: string, version?: number): string
  toolsStatus(): Promise<ToolsStatus>
  updateYtdlp(): Promise<TaskInfo>
  startAnalysis(id: string, model?: WhisperModelName, reclassify?: boolean): Promise<TaskInfo>
  analysisStatus(id: string): Promise<AnalysisStatus>
  listMoments(id: string): Promise<MomentsResponse>
  updateMoment(id: string, momentId: string, patch: Partial<MomentPatch>): Promise<Moment>
  rescoreMoments(id: string, req?: Partial<RescoreRequest>): Promise<MomentsResponse>
  momentThumbUrl(id: string, momentId: string): string
  getStreamerProfile(id: string): Promise<StreamerProfile>
  addManualMoment(id: string, body: ManualMomentCreate): Promise<Moment>
  deleteManualMoment(id: string, momentId: string): Promise<MomentsResponse>
  /** Glue two moments into one clip (the gap is cut); deleteManualMoment undoes it. */
  mergeMoments(id: string, ids: [string, string]): Promise<Moment>
  exportLabels(id: string, reviewedUntil?: number): Promise<LabelsExportResult>
  updateStreamerProfile(id: string, body: StreamerProfileUpdate): Promise<StreamerProfile>
  listModels(): Promise<ModelInfo[]>
  downloadModel(modelId: string): Promise<TaskInfo>
  getComposition(id: string): Promise<BatchComposition>
  putComposition(id: string, batch: BatchComposition): Promise<BatchComposition>
  getClipComposition(id: string, momentId: string): Promise<ClipCompositionView>
  putClipComposition(id: string, momentId: string, clip: ClipComposition): Promise<ClipCompositionView>
  autocropClip(id: string, momentId: string): Promise<ClipCompositionView>
  clipPreviewUrl(id: string, momentId: string, t: number, version: string): string
  /** The original frame at clip time t (display proportions) for the crop / webcam rectangle. */
  clipSourceFrameUrl(id: string, momentId: string, t: number): string
  /** Copy this clip's layout / crop / fit / PiP / webcam settings to every selected clip. */
  applyClipCompositionToAll(id: string, momentId: string): Promise<ClipCompositionView>
  listBackgrounds(): Promise<Background[]>
  addBackground(path: string, category: string, name?: string): Promise<Background>
  backgroundThumbUrl(backgroundId: string): string
  uploadBanner(id: string, path: string, momentId?: string): Promise<BannerInfo>
  /** PNG watermark / logo for every clip of the batch. */
  uploadWatermark(id: string, path: string): Promise<BannerInfo>
  removeWatermark(id: string): Promise<BatchComposition>
  /** Remove the banner from this clip or from every clip; returns the snapshot that undoes it. */
  removeClipBanner(id: string, momentId: string, scope: 'clip' | 'all'): Promise<BannerRemoval>
  restoreClipBanner(id: string, momentId: string, snapshot: BannerSnapshot): Promise<ClipCompositionView>
  /** The project's banner library (files in <project>/assets) with how often each is used. */
  listBanners(id: string): Promise<LibraryBanner[]>
  /** Delete a banner file (refused with banner_in_use while referenced). */
  deleteLibraryBanner(id: string, name: string): Promise<LibraryBanner[]>
  /** Use a library banner again: for one clip (momentId) or the whole batch. */
  useLibraryBanner(id: string, name: string, momentId?: string): Promise<BannerInfo>
  assetUrl(id: string, name: string): string
  getSafeZones(): Promise<SafeZonesConfig>
  // stage 5: clip editor
  getClipEdit(id: string, momentId: string): Promise<ClipEditView>
  uploadMusic(id: string, path: string): Promise<MusicInfo>
  applyClipMusicToAll(id: string, momentId: string): Promise<ClipEditView>
  /** Timeline tracks for a source range: waveform, chat activity, word boundaries. */
  getTracks(id: string, start: number, end: number): Promise<ClipTracks>
  putClipEdit(id: string, momentId: string, body: ClipEditPut): Promise<ClipEditView>
  /** The exact ASS script the export burns in (output time, after cuts). */
  getClipSubtitles(id: string, momentId: string): Promise<string>
  ensureClipProxy(id: string, momentId: string): Promise<ClipEditView>
  renderClip(id: string, momentId: string): Promise<TaskInfo>
  listSubtitleStyles(): Promise<SubtitleStyle[]>
  listFonts(): Promise<FontInfo[]>
  createSubtitlePreset(body: SubtitlePresetCreate): Promise<SubtitleStyle>
  deleteSubtitlePreset(presetId: string): Promise<SubtitleStyle[]>
  fontUrl(file: string): string
  listEmoji(): Promise<EmojiInfo[]>
  emojiUrl(file: string): string
  // stage 6: settings, system, export
  getSettings(): Promise<SettingsView>
  putSettings(settings: AppSettings): Promise<SettingsView>
  getSystem(): Promise<SystemSnapshot>
  pauseProcessing(): Promise<{ paused: boolean }>
  resumeProcessing(): Promise<{ paused: boolean }>
  listEncoders(): Promise<EncoderInfo[]>
  listExportPresets(): Promise<ExportPreset[]>
  getExportSettings(id: string): Promise<ExportSettings>
  putExportSettings(id: string, settings: ExportSettings): Promise<ExportSettings>
  getExportState(id: string): Promise<ExportState>
  startExport(id: string, momentIds?: string[]): Promise<ExportState>
  cancelExportClip(id: string, momentId: string): Promise<ExportState>
  retryExportClip(id: string, momentId: string): Promise<ExportState>
  resumeExport(id: string): Promise<ExportState>
  /** «Trim to the limit»: the clip ends in the last pause between words within maxS seconds. */
  fitClipToLimit(id: string, momentId: string, maxS: number): Promise<ExportState>
  /** Look templates: layout + subtitle style + overlays + music, saved once, applied to any clip. */
  /** Compilations: built and running, newest first. */
  listCompilations(): Promise<Compilation[]>
  /** «Build the best»: top library clips by score within a total length. */
  pickCompilation(req: Partial<CompilationPick>): Promise<CompilationPicked>
  startCompilation(req: CompilationRequest): Promise<Compilation>
  /** Forget a finished compilation (its files stay). */
  deleteCompilation(id: string): Promise<Compilation[]>
  listTemplates(): Promise<LookTemplate[]>
  createTemplate(req: TemplateCreate): Promise<LookTemplate>
  deleteTemplate(id: string): Promise<LookTemplate[]>
  templateThumbUrl(id: string): string
  applyTemplate(projectId: string, templateId: string, scope: 'clip' | 'selected', momentId?: string): Promise<TemplateApplied>
  restoreTemplate(projectId: string, undo: TemplateUndo): Promise<unknown>
  /** Title / caption / hashtags per platform (saved drafts, else template drafts). */
  getClipPosts(id: string, momentId: string): Promise<ClipPosts>
  /** New drafts: local model (Ollama) if available, else templates; edited drafts stay unless force. */
  generateClipPosts(id: string, momentId: string, req?: Partial<PostsGenerate>): Promise<ClipPosts>
  putClipPost(id: string, momentId: string, platform: string, body: PostPut): Promise<ClipPosts>
  /** Selected clips of every ready project and what still needs exporting. */
  approvedClips(): Promise<ApprovedSummary>
  /** One export per project with unexported selected clips (targets: set these platforms everywhere first). */
  exportAllApproved(targets?: ExportSettings['targets']): Promise<ApprovedSummary>
  // stage 7
  listGpus(): Promise<GpuView>
  getAiDevice(): Promise<AiDeviceStatus>
  checkLlm(): Promise<LlmCheckResult>
  getLlmStatus(): Promise<LlmStatus>
  pullOllamaModel(): Promise<TaskInfo>
  getCache(): Promise<CacheInfo>
  clearCache(): Promise<CacheInfo>
  changeFolder(req: MoveRequest): Promise<TaskInfo>
  checkUpdates(): Promise<UpdateInfo>
}

/** Editor preview video (composition + cuts) served by the main process. */
export function proxyUrl(projectId: string, momentId: string, key: string): string {
  return `streamcut-media://project/${encodeURIComponent(projectId)}/proxy/${momentId}/${key}`
}

/** Background music of the editor preview (served by main from the project's assets). */
export function musicUrl(projectId: string, asset: string): string {
  return `streamcut-media://project/${encodeURIComponent(projectId)}/music/${encodeURIComponent(asset)}`
}

export function createEngineClient(baseUrl: string, token: string, fetchFn: typeof fetch = fetch): EngineClient {
  async function request<T>(method: string, path: string, body?: unknown, asText = false): Promise<T> {
    let res: Response
    try {
      res = await fetchFn(`${baseUrl}${path}`, {
        method,
        headers: {
          [ENGINE_TOKEN_HEADER]: token,
          ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
      })
    } catch (err) {
      throw new EngineApiError('network', String(err), 0)
    }
    if (!res.ok) {
      const data = (await res.json().catch(() => null)) as Partial<ErrorResponse> | null
      throw new EngineApiError(data?.code ?? 'unknown', data?.message ?? res.statusText, res.status, data?.params ?? {})
    }
    return (asText ? await res.text() : await res.json()) as T
  }

  const project = (id: string) => `/projects/${encodeURIComponent(id)}`
  /** `?a=1&b=x` from the set fields (null/undefined/'' dropped). */
  const queryString = (params: object) => {
    const q = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') q.set(k, String(v))
    const s = q.toString()
    return s ? `?${s}` : ''
  }

  return {
    health: () => request('GET', '/health'),
    listTasks: () => request('GET', '/tasks'),
    startDemoTask: (req = {}) => request('POST', '/tasks/demo', req),
    cancelTask: (id) => request('POST', `/tasks/${encodeURIComponent(id)}/cancel`),
    promoteTask: (id) => request('POST', `/tasks/${encodeURIComponent(id)}/promote`),
    probeLink: (url) => request('POST', '/source/probe', { url }),
    listProjects: () => request('GET', '/projects'),
    getProject: (id) => request('GET', project(id)),
    createProjectFromUrl: (req) => request('POST', '/projects/from-url', req),
    createProjectFromFile: (path, autoAnalyze = false) => request('POST', '/projects/from-file', { path, auto_analyze: autoAnalyze }),
    listChannelVods: (url, limit) => request('POST', '/channels/vods', { url, limit }),
    listWatchedChannels: () => request('GET', '/channels'),
    addWatchedChannel: (req) => request('POST', '/channels', req),
    patchWatchedChannel: (id, patch) => request('PATCH', `/channels/${encodeURIComponent(id)}`, patch),
    removeWatchedChannel: (id) => request('DELETE', `/channels/${encodeURIComponent(id)}`, undefined, true),
    checkChannel: (id) => request('POST', `/channels/${encodeURIComponent(id)}/check`),
    checkAllChannels: () => request('POST', '/channels/check-all'),
    queueBatch: (req) => request('POST', '/batch', req),
    searchLibrary: (query) => request('GET', `/library${queryString(query)}`),
    rebuildLibrary: () => request('POST', '/library/rebuild'),
    retryProject: (id) => request('POST', `${project(id)}/retry`),
    downloadFullVideo: (id) => request('POST', `${project(id)}/full-video`),
    posterUrl: (id, version = 0) =>
      `${baseUrl}${project(id)}/poster?token=${encodeURIComponent(token)}&v=${version}`,
    toolsStatus: () => request('GET', '/tools'),
    updateYtdlp: () => request('POST', '/tools/ytdlp/update'),
    startAnalysis: (id, model, reclassify) =>
      request('POST', `${project(id)}/analysis`, { ...(model ? { model } : {}), ...(reclassify ? { reclassify } : {}) }),
    analysisStatus: (id) => request('GET', `${project(id)}/analysis`),
    listMoments: (id) => request('GET', `${project(id)}/moments`),
    updateMoment: (id, momentId, patch) =>
      request('PATCH', `${project(id)}/moments/${encodeURIComponent(momentId)}`, patch),
    rescoreMoments: (id, req = {}) => request('POST', `${project(id)}/moments/rescore`, req),
    momentThumbUrl: (id, momentId) =>
      `${baseUrl}${project(id)}/moments/${encodeURIComponent(momentId)}/thumb?token=${encodeURIComponent(token)}`,
    getStreamerProfile: (id) => request('GET', `${project(id)}/profile`),
    addManualMoment: (id, body) => request('POST', `${project(id)}/moments/manual`, body),
    deleteManualMoment: (id, momentId) => request('DELETE', `${project(id)}/moments/manual/${encodeURIComponent(momentId)}`),
    mergeMoments: (id, ids) => request('POST', `${project(id)}/moments/merge`, { ids }),
    exportLabels: (id, reviewedUntil) =>
      request('POST', `${project(id)}/labels`, reviewedUntil != null ? { reviewed_until: reviewedUntil } : {}),
    updateStreamerProfile: (id, body) => request('PUT', `${project(id)}/profile`, body),
    listModels: () => request('GET', '/models'),
    downloadModel: (modelId) => request('POST', `/models/${encodeURIComponent(modelId)}/download`),
    getComposition: (id) => request('GET', `${project(id)}/composition`),
    putComposition: (id, batch) => request('PUT', `${project(id)}/composition`, batch),
    getClipComposition: (id, mid) => request('GET', `${project(id)}/clips/${encodeURIComponent(mid)}/composition`),
    putClipComposition: (id, mid, clip) => request('PUT', `${project(id)}/clips/${encodeURIComponent(mid)}/composition`, clip),
    autocropClip: (id, mid) => request('POST', `${project(id)}/clips/${encodeURIComponent(mid)}/autocrop`),
    clipPreviewUrl: (id, mid, t, version) =>
      `${baseUrl}${project(id)}/clips/${encodeURIComponent(mid)}/preview?t=${t.toFixed(1)}&v=${encodeURIComponent(version)}&token=${encodeURIComponent(token)}`,
    clipSourceFrameUrl: (id, mid, t) =>
      `${baseUrl}${project(id)}/clips/${encodeURIComponent(mid)}/source-frame?t=${t.toFixed(1)}&token=${encodeURIComponent(token)}`,
    applyClipCompositionToAll: (id, mid) => request('POST', `${project(id)}/clips/${encodeURIComponent(mid)}/composition/apply-all`),
    listBackgrounds: () => request('GET', '/backgrounds'),
    addBackground: (path, category, name) => request('POST', '/backgrounds', { path, category, ...(name ? { name } : {}) }),
    backgroundThumbUrl: (bid) => `${baseUrl}/backgrounds/${encodeURIComponent(bid)}/thumb?token=${encodeURIComponent(token)}`,
    uploadWatermark: (id, path) => request('POST', `${project(id)}/watermark`, { path }),
    removeWatermark: (id) => request('DELETE', `${project(id)}/watermark`),
    uploadBanner: (id, path, mid) =>
      request('POST', `${project(id)}/banner${mid ? `?moment_id=${encodeURIComponent(mid)}` : ''}`, { path }),
    removeClipBanner: (id, mid, scope) => request('DELETE', `${project(id)}/clips/${encodeURIComponent(mid)}/banner?scope=${scope}`),
    restoreClipBanner: (id, mid, snapshot) => request('POST', `${project(id)}/clips/${encodeURIComponent(mid)}/banner/restore`, snapshot),
    listBanners: (id) => request('GET', `${project(id)}/banners`),
    deleteLibraryBanner: (id, name) => request('DELETE', `${project(id)}/banners/${encodeURIComponent(name)}`),
    useLibraryBanner: (id, name, mid) =>
      request('POST', `${project(id)}/banners/${encodeURIComponent(name)}/use${mid ? `?moment_id=${encodeURIComponent(mid)}` : ''}`),
    assetUrl: (id, name) => `${baseUrl}${project(id)}/assets/${encodeURIComponent(name)}?token=${encodeURIComponent(token)}`,
    getSafeZones: () => request('GET', '/safezones'),
    getClipEdit: (id, mid) => request('GET', `${project(id)}/clips/${encodeURIComponent(mid)}/edit`),
    uploadMusic: (id, path) => request('POST', `${project(id)}/music`, { path }),
    applyClipMusicToAll: (id, mid) => request('POST', `${project(id)}/clips/${encodeURIComponent(mid)}/music/apply-all`),
    getTracks: (id, start, end) => request('GET', `${project(id)}/tracks?start=${start.toFixed(2)}&end=${end.toFixed(2)}`),
    putClipEdit: (id, mid, body) => request('PUT', `${project(id)}/clips/${encodeURIComponent(mid)}/edit`, body),
    getClipSubtitles: (id, mid) => request('GET', `${project(id)}/clips/${encodeURIComponent(mid)}/subtitles.ass`, undefined, true),
    ensureClipProxy: (id, mid) => request('POST', `${project(id)}/clips/${encodeURIComponent(mid)}/proxy`),
    renderClip: (id, mid) => request('POST', `${project(id)}/clips/${encodeURIComponent(mid)}/render`),
    listSubtitleStyles: () => request('GET', '/subtitle-styles'),
    listFonts: () => request('GET', '/fonts'),
    createSubtitlePreset: (body) => request('POST', '/subtitle-presets', body),
    deleteSubtitlePreset: (presetId) => request('DELETE', `/subtitle-presets/${encodeURIComponent(presetId)}`),
    getSettings: () => request('GET', '/settings'),
    putSettings: (settings) => request('PUT', '/settings', settings),
    getSystem: () => request('GET', '/system'),
    pauseProcessing: () => request('POST', '/system/pause'),
    resumeProcessing: () => request('POST', '/system/resume'),
    listEncoders: () => request('GET', '/encoders'),
    listExportPresets: () => request('GET', '/export-presets'),
    getExportSettings: (id) => request('GET', `${project(id)}/export/settings`),
    putExportSettings: (id, settings) => request('PUT', `${project(id)}/export/settings`, settings),
    getExportState: (id) => request('GET', `${project(id)}/export`),
    startExport: (id, momentIds) => request('POST', `${project(id)}/export`, momentIds ? { moment_ids: momentIds } : {}),
    cancelExportClip: (id, mid) => request('POST', `${project(id)}/export/${encodeURIComponent(mid)}/cancel`),
    retryExportClip: (id, mid) => request('POST', `${project(id)}/export/${encodeURIComponent(mid)}/retry`),
    resumeExport: (id) => request('POST', `${project(id)}/export/resume`),
    fitClipToLimit: (id, mid, maxS) => request('POST', `${project(id)}/clips/${encodeURIComponent(mid)}/fit`, { max_s: maxS }),
    approvedClips: () => request('GET', '/exports/approved'),
    listCompilations: () => request('GET', '/compilations'),
    pickCompilation: (req) => request('POST', '/compilations/pick', req),
    startCompilation: (req) => request('POST', '/compilations', req),
    deleteCompilation: (id) => request('DELETE', `/compilations/${encodeURIComponent(id)}`),
    listTemplates: () => request('GET', '/templates'),
    createTemplate: (req) => request('POST', '/templates', req),
    deleteTemplate: (id) => request('DELETE', `/templates/${encodeURIComponent(id)}`),
    templateThumbUrl: (id) => `${baseUrl}/templates/${encodeURIComponent(id)}/thumb?token=${encodeURIComponent(token)}`,
    applyTemplate: (pid, tid, scope, mid) =>
      request('POST', `${project(pid)}/templates/${encodeURIComponent(tid)}/apply`, { scope, ...(mid ? { moment_id: mid } : {}) }),
    restoreTemplate: (pid, undo) => request('POST', `${project(pid)}/templates/restore`, undo, true),
    getClipPosts: (id, mid) => request('GET', `${project(id)}/clips/${encodeURIComponent(mid)}/posts`),
    generateClipPosts: (id, mid, req = {}) => request('POST', `${project(id)}/clips/${encodeURIComponent(mid)}/posts/generate`, req),
    putClipPost: (id, mid, platform, body) =>
      request('PUT', `${project(id)}/clips/${encodeURIComponent(mid)}/posts/${encodeURIComponent(platform)}`, body),
    exportAllApproved: (targets) => request('POST', '/exports/all', targets ? { targets } : {}),
    listGpus: () => request('GET', '/gpus'),
    getAiDevice: () => request('GET', '/ai-device'),
    checkLlm: () => request('POST', '/llm/check'),
    getLlmStatus: () => request('GET', '/llm/status'),
    pullOllamaModel: () => request('POST', '/llm/ollama/pull'),
    getCache: () => request('GET', '/cache'),
    clearCache: () => request('POST', '/cache/clear'),
    changeFolder: (req) => request('POST', '/folders/move', req),
    checkUpdates: () => request('GET', '/updates/check'),
    fontUrl: (file) => `${baseUrl}/fonts/${encodeURIComponent(file)}?token=${encodeURIComponent(token)}`,
    listEmoji: () => request('GET', '/emoji'),
    emojiUrl: (file) => `${baseUrl}/emoji/${encodeURIComponent(file)}?token=${encodeURIComponent(token)}`,
  }
}
