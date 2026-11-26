import { useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../components/ui'

export function Field({ title, children }: { title: string; children: ReactNode }) {
  return <label className="grid gap-1 text-xs text-muted"><span>{title}</span>{children}</label>
}

export function NumberField({ title, value, min, max, commit }: {
  title: string; value: number; min: number; max: number; commit: (v: number) => void
}) {
  const [draft, edit] = useState<string | null>(null)
  function finish() {
    if (draft !== null && draft.trim()) {
      const n = Number(draft)
      if (Number.isFinite(n)) commit(Math.max(min, Math.min(max, Math.round(n))))
    }
    edit(null)
  }
  return <Field title={title}><input type="number" value={draft ?? Math.round(value)} min={min} max={max}
    onChange={e => edit(e.target.value)} onBlur={finish}
    onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }} /></Field>
}

export function Upload({ accept, label, onFile }: { accept: string; label: string; onFile: (file: File) => void }) {
  return <label className="relative block cursor-pointer rounded-ctl border border-border p-2 text-center text-xs focus-within:ring-2 focus-within:ring-accent">
    {label}<input type="file" accept={accept} aria-label={label} className="absolute inset-0 w-full cursor-pointer opacity-0"
      onChange={e => { const file = e.target.files?.[0]; if (file) onFile(file); e.target.value = '' }} />
  </label>
}

export function Choice<T extends string>({ options, value, onChange, labels }: {
  options: readonly T[]; value: T; onChange: (v: T) => void; labels?: (v: T) => string
}) {
  const { t } = useTranslation()
  return <div className="flex flex-wrap gap-1">{options.map(v =>
    <Button key={v} size="sm" aria-pressed={v === value} className={v === value ? 'border-accent text-fg' : ''}
      onClick={() => onChange(v)}>{labels ? labels(v) : t('composition.' + v)}</Button>)}</div>
}
