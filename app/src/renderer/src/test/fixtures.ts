import type { LinkInfo, Project, TaskInfo } from '@streamcut/shared'

export function makeProject(patch: Partial<Project> = {}): Project {
  return {
    schema_version: 1,
    id: 'Мой стрим',
    name: 'Мой стрим',
    dir: 'C:/Videos/StreamCut/проекты/Мой стрим',
    created_at: 1,
    updated_at: 2,
    status: 'created',
    source: { kind: 'url', url: 'https://youtu.be/dQw4w9WgXcQ', platform: 'youtube', quality_label: '1080p60', fast_mode: false, fast_fallback: false },
    metadata: { title: 'Мой стрим', channel: 'Канал', duration_s: 2772, size_bytes: 1503238553, has_chat: false },
    paths: { video: null, audio: null, chat: null, poster: null },
    error: null,
    task_id: null,
    ...patch,
  } as Project
}

export function makeTask(patch: Partial<TaskInfo> = {}): TaskInfo {
  return {
    id: 't1',
    kind: 'download',
    status: 'running',
    progress: 0,
    message: '',
    error: null,
    error_code: null,
    stage: null,
    transfer: null,
    eta_s: null,
    ref: null,
    created_at: 1,
    paused: false,
    items: null,
    queue_position: null,
    count: null,
    ...patch,
  }
}

export function makeProbe(patch: Partial<LinkInfo> = {}): LinkInfo {
  return {
    url: 'https://youtu.be/dQw4w9WgXcQ',
    platform: 'youtube',
    kind: 'video',
    video_id: 'dQw4w9WgXcQ',
    start_s: null,
    title: 'Стрим',
    channel: 'Канал',
    duration_s: 2772,
    thumbnail_url: null,
    has_chat: false,
    qualities: [
      { id: 'q1', label: '1080p60', height: 1080, fps: 60, size_bytes: 1503238553, size_is_approx: false },
      { id: 'q2', label: '720p', height: 720, fps: 30, size_bytes: 524288000, size_is_approx: true },
    ],
    ...patch,
  }
}
