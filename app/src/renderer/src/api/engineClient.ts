// Typed REST client for the engine. Types come from the shared contract.
import {
  ENGINE_TOKEN_HEADER,
  type DemoTaskRequest,
  type ErrorResponse,
  type HealthResponse,
  type TaskInfo,
} from '@streamcut/shared'

export class EngineApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
  ) {
    super(message)
  }
}

export interface EngineClient {
  health(): Promise<HealthResponse>
  listTasks(): Promise<TaskInfo[]>
  startDemoTask(req?: Partial<DemoTaskRequest>): Promise<TaskInfo>
  cancelTask(id: string): Promise<TaskInfo>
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
      throw new EngineApiError(data?.code ?? 'unknown', data?.message ?? res.statusText, res.status)
    }
    return (await res.json()) as T
  }

  return {
    health: () => request('GET', '/health'),
    listTasks: () => request('GET', '/tasks'),
    startDemoTask: (req = {}) => request('POST', '/tasks/demo', req),
    cancelTask: (id) => request('POST', `/tasks/${encodeURIComponent(id)}/cancel`),
  }
}
