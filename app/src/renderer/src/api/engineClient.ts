// Typed REST client for the engine. Types come from the shared contract.
import {
  type Composition, type CompositionPatch, type CompositionAsset, type AssetImport,
  type PreviewRequest, type CompositionPreview,
  ENGINE_TOKEN_HEADER,
  type CreateFromUrlRequest,
  type DemoTaskRequest,
  type ErrorResponse,
  type HealthResponse,
  type AnalysisStatus,
  type LinkInfo,
  type ModelInfo,
  type Moment,
  type MomentPatch,
  type MomentsResponse,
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
  composition(id: string): Promise<Composition>
  saveComposition(id: string, patch: CompositionPatch): Promise<Composition>
  assets(id: string): Promise<CompositionAsset[]>
  importAsset(id: string, body: AssetImport): Promise<CompositionAsset>
  assetUrl(id: string, asset: string): string
  preview(id: string, body: PreviewRequest, signal?: AbortSignal): Promise<CompositionPreview>
  health(): Promise<HealthResponse>
  listTasks(): Promise<TaskInfo[]>
  startDemoTask(req?: Partial<DemoTaskRequest>): Promise<TaskInfo>
  cancelTask(id: string): Promise<TaskInfo>
  probeLink(url: string): Promise<LinkInfo>
  listProjects(): Promise<Project[]>
  getProject(id: string): Promise<Project>
  createProjectFromUrl(req: CreateFromUrlRequest): Promise<ProjectTaskResponse>
  createProjectFromFile(path: string): Promise<ProjectTaskResponse>
  retryProject(id: string): Promise<ProjectTaskResponse>
  /** URL for <img src>: token goes in the query because images cannot send headers. */
  posterUrl(id: string, version?: number): string
  toolsStatus(): Promise<ToolsStatus>
  updateYtdlp(): Promise<TaskInfo>
  startAnalysis(id: string, model?: WhisperModelName): Promise<TaskInfo>
  analysisStatus(id: string): Promise<AnalysisStatus>
  listMoments(id: string): Promise<MomentsResponse>
  updateMoment(id: string, momentId: string, patch: Partial<MomentPatch>): Promise<Moment>
  rescoreMoments(id: string, req?: Partial<RescoreRequest>): Promise<MomentsResponse>
  momentThumbUrl(id: string, momentId: string): string
  listModels(): Promise<ModelInfo[]>
  downloadModel(modelId: string): Promise<TaskInfo>
}

export function createEngineClient(baseUrl: string, token: string, fetchFn: typeof fetch = fetch): EngineClient {
  async function request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
    let res: Response
    try {
      res = await fetchFn(`${baseUrl}${path}`, {
        signal,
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
    return (await res.json()) as T
  }

  const project = (id: string) => `/projects/${encodeURIComponent(id)}`
  const composition = (id: string) => `${project(id)}/composition`

  return {
    composition: (id) => request('GET', composition(id)),
    saveComposition: (id, patch) => request('PATCH', composition(id), patch),
    assets: (id) => request('GET', composition(id) + '/assets'),
    importAsset: (id, body) => request('POST', composition(id) + '/assets', body),
    assetUrl: (id, asset) => `${baseUrl}${composition(id)}/assets/${encodeURIComponent(asset)}?token=${encodeURIComponent(token)}`,
    preview: (id, body, signal) => request('POST', composition(id) + '/preview', body, signal),
    health: () => request('GET', '/health'),
    listTasks: () => request('GET', '/tasks'),
    startDemoTask: (req = {}) => request('POST', '/tasks/demo', req),
    cancelTask: (id) => request('POST', `/tasks/${encodeURIComponent(id)}/cancel`),
    probeLink: (url) => request('POST', '/source/probe', { url }),
    listProjects: () => request('GET', '/projects'),
    getProject: (id) => request('GET', project(id)),
    createProjectFromUrl: (req) => request('POST', '/projects/from-url', req),
    createProjectFromFile: (path) => request('POST', '/projects/from-file', { path }),
    retryProject: (id) => request('POST', `${project(id)}/retry`),
    posterUrl: (id, version = 0) =>
      `${baseUrl}${project(id)}/poster?token=${encodeURIComponent(token)}&v=${version}`,
    toolsStatus: () => request('GET', '/tools'),
    updateYtdlp: () => request('POST', '/tools/ytdlp/update'),
    startAnalysis: (id, model) => request('POST', `${project(id)}/analysis`, model ? { model } : {}),
    analysisStatus: (id) => request('GET', `${project(id)}/analysis`),
    listMoments: (id) => request('GET', `${project(id)}/moments`),
    updateMoment: (id, momentId, patch) =>
      request('PATCH', `${project(id)}/moments/${encodeURIComponent(momentId)}`, patch),
    rescoreMoments: (id, req = {}) => request('POST', `${project(id)}/moments/rescore`, req),
    momentThumbUrl: (id, momentId) =>
      `${baseUrl}${project(id)}/moments/${encodeURIComponent(momentId)}/thumb?token=${encodeURIComponent(token)}`,
    listModels: () => request('GET', '/models'),
    downloadModel: (modelId) => request('POST', `/models/${encodeURIComponent(modelId)}/download`),
  }
}
