import { cn } from './cn'

/** value: 0..1 */
export function ProgressBar({ value, className }: { value: number; className?: string }) {
  const pct = Math.round(Math.min(Math.max(value, 0), 1) * 100)
  return (
    <div
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct}
      className={cn('h-1.5 w-full overflow-hidden rounded-full bg-surface-3', className)}
    >
      <div className="h-full rounded-full bg-accent-gradient transition-[width] duration-200" style={{ width: `${pct}%` }} />
    </div>
  )
}
