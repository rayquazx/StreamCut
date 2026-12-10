// Mirror of engine export/naming.py for the live file-name example (the engine stays the source of truth).

const FORBIDDEN = /[<>:"/\\|?*\x00-\x1f]/g
const KEEP = /[^\p{L}\p{N}_\s\-.()]+/gu
const VARS: Record<string, 'n' | 'title' | 'category' | 'project' | 'date' | 'platform'> = {
  номер: 'n', тема: 'title', категория: 'category', проект: 'project', дата: 'date', площадка: 'platform',
  n: 'n', title: 'title', category: 'category', project: 'project', date: 'date', platform: 'platform',
}

export function cleanName(text: string, maxLen = 60): string {
  const s = text.replace(/[«»“”]/g, '').replace(FORBIDDEN, ' ').replace(KEEP, '').trim().replace(/\s+/g, '_')
  return s.replace(/^[._ ]+|[._ ]+$/g, '').slice(0, maxLen).replace(/[._ ]+$/, '')
}

export function exampleName(template: string, v: { index: number; title: string; category: string; project: string; ext: string; platform?: string }): string {
  const today = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  const values = {
    n: pad(v.index),
    title: cleanName(v.title) || 'clip',
    category: cleanName(v.category, 20),
    project: cleanName(v.project, 40),
    date: `${today.getFullYear()}-${pad(today.getMonth() + 1)}-${pad(today.getDate())}`,
    platform: cleanName(v.platform ?? '', 30),
  }
  let stem = template.trim().replace(/\{([^{}]+)\}/g, (m, key: string) => {
    const k = VARS[key.toLowerCase()]
    return k ? values[k] : m
  })
  stem = stem.replace(new RegExp(`\\.${v.ext}$`, 'i'), '').replace(FORBIDDEN, '_').replace(/^[ .]+|[ .]+$/g, '') || pad(v.index)
  return `${stem.slice(0, 150)}.${v.ext}`
}
