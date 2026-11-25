// Friendly aliases over the generated contract. App code imports from here only.
import type { components } from './api.gen'

type Schemas = components['schemas']

export type HealthResponse = Schemas['HealthResponse']
export type TaskInfo = Schemas['TaskInfo']
export type TaskStatus = Schemas['TaskStatus']
export type DemoTaskRequest = Schemas['DemoTaskRequest']
export type ErrorResponse = Schemas['ErrorResponse']
export type WsHello = Schemas['WsHello']
export type WsTaskUpdate = Schemas['WsTaskUpdate']
export type WsServerMessage = WsHello | WsTaskUpdate

export type { components, paths, operations } from './api.gen'

export const ENGINE_TOKEN_HEADER = 'X-Engine-Token'
