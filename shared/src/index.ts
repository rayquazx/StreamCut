// Friendly aliases over the generated contract. App code imports from here only.
import type { components } from './api.gen'

type Schemas = components['schemas']

export type Composition = Schemas['Composition']
export type CompositionPatch = Schemas['CompositionPatch']
export type ClipComposition = Schemas['ClipComposition']
export type FrameSize = Schemas['FrameSize']
export type CompositionAsset = Schemas['CompositionAsset']
export type AssetImport = Schemas['AssetImport']
export type PreviewRequest = Schemas['PreviewRequest']
export type CompositionPreview = Schemas['CompositionPreview']

export type HealthResponse = Schemas['HealthResponse']
export type TaskInfo = Schemas['TaskInfo']
export type TaskStatus = Schemas['TaskStatus']
export type TaskTransfer = Schemas['TaskTransfer']
export type DemoTaskRequest = Schemas['DemoTaskRequest']
export type ErrorResponse = Schemas['ErrorResponse']
export type WsHello = Schemas['WsHello']
export type WsTaskUpdate = Schemas['WsTaskUpdate']
export type WsServerMessage = WsHello | WsTaskUpdate

export type Platform = Schemas['Platform']
export type LinkKind = Schemas['LinkKind']
export type LinkInfo = Schemas['LinkInfo']
export type QualityOption = Schemas['QualityOption']
export type Project = Schemas['Project']
export type ProjectStatus = Schemas['ProjectStatus']
export type ProjectTaskResponse = Schemas['ProjectTaskResponse']
export type CreateFromUrlRequest = Schemas['CreateFromUrlRequest']
export type CreateFromFileRequest = Schemas['CreateFromFileRequest']
export type ToolsStatus = Schemas['ToolsStatus']
export type ToolInfo = Schemas['ToolInfo']
export type Moment = Schemas['Moment']
export type MomentCategory = Schemas['MomentCategory']
export type MomentReason = Schemas['MomentReason']
export type MomentPatch = Schemas['MomentPatch']
export type MomentsResponse = Schemas['MomentsResponse']
export type RescoreRequest = Schemas['RescoreRequest']
export type AnalysisStatus = Schemas['AnalysisStatus']
export type ProjectAnalysis = Schemas['ProjectAnalysis']
export type WhisperModelName = Schemas['WhisperModelName']
export type ModelInfo = Schemas['ModelInfo']

export type { components, paths, operations } from './api.gen'

export const ENGINE_TOKEN_HEADER = 'X-Engine-Token'

/** Local video containers the engine imports (keep in sync with engine config.VIDEO_EXTENSIONS). */
export const SUPPORTED_VIDEO_EXTENSIONS = ['mp4', 'mov', 'mkv', 'webm', 'avi', 'ts', 'm2ts', 'flv'] as const
