// Typed REST client for the engine. Types come from the shared contract.
import {
  ENGINE_TOKEN_HEADER,
  type CreateFromUrlRequest,
  type DemoTaskRequest,
  type ErrorResponse,
  type HealthResponse,
  type LinkInfo,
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
}

export function createEngineClient(baseUrl: string, token: string, fetchFn: typeof fetch = fetch): EngineClient {
  async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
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
    return (await res.json()) as T
  }

  const project = (id: string) => `/projects/${encodeURIComponent(id)}`

  return {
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
  }
}
