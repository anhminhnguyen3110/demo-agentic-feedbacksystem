export default function ConfidenceBar({ value, threshold = 0.6 }: { value: number; threshold?: number }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100)
  const color = value < threshold ? "bg-rose-500" : "bg-emerald-500"
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-slate-200">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs tabular-nums text-slate-600">{value.toFixed(2)}</span>
    </div>
  )
}
