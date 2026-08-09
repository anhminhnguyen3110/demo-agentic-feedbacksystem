import { useOutletContext } from "react-router-dom"
import { LayoutContext } from "../../components/Layout"

function StatCard({
  label,
  value,
  hint,
  valueClassName,
}: {
  label: string
  value: string
  hint: string
  valueClassName?: string
}) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">{label}</div>
      <div className={`mt-2 text-3xl font-bold text-slate-900 ${valueClassName ?? ""}`}>{value}</div>
      <div className="mt-1 text-xs text-slate-400">{hint}</div>
    </div>
  )
}

function BreakdownBar({ label, count, max, color }: { label: string; count: number; max: number; color: string }) {
  const pct = max === 0 ? 0 : Math.round((count / max) * 100)
  return (
    <div>
      <div className="flex items-center justify-between text-sm text-slate-700">
        <span>{label}</span>
        <span className="tabular-nums text-slate-500">{count}</span>
      </div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  )
}

function countBy<T extends string>(values: (T | null)[]): Record<string, number> {
  const counts: Record<string, number> = {}
  for (const value of values) {
    if (!value) continue
    counts[value] = (counts[value] ?? 0) + 1
  }
  return counts
}

export default function DashboardPage() {
  const { items } = useOutletContext<LayoutContext>()
  const triaged = items.filter((item) => item.status !== "queued")
  const awaiting = triaged.filter((item) => item.status === "awaiting_review")
  const confidences = triaged.map((item) => item.confidence).filter((c): c is number => c !== null)
  const avgConfidence = confidences.length ? confidences.reduce((a, b) => a + b, 0) / confidences.length : 0
  const dataGaps = triaged.filter((item) => item.customer_id !== null && item.customer_email === null).length

  const categoryCounts = countBy(triaged.map((item) => item.category))
  const urgencyCounts = countBy(triaged.map((item) => item.urgency))
  const confidenceBuckets = {
    "0.90 – 1.00": confidences.filter((c) => c >= 0.9).length,
    "0.80 – 0.89": confidences.filter((c) => c >= 0.8 && c < 0.9).length,
    "0.60 – 0.79": confidences.filter((c) => c >= 0.6 && c < 0.8).length,
    "below 0.60": confidences.filter((c) => c < 0.6).length,
  }

  const maxCategory = Math.max(1, ...Object.values(categoryCounts))
  const maxUrgency = Math.max(1, ...Object.values(urgencyCounts))
  const maxConfidence = Math.max(1, ...Object.values(confidenceBuckets))
  const URGENCY_COLOR: Record<string, string> = { high: "bg-rose-500", medium: "bg-amber-500", low: "bg-blue-300" }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Dashboard</h1>
        <p className="mt-1 text-sm text-slate-500">
          Computed in the browser from the submissions this console has seen — the API has no aggregate endpoint yet.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard label="Triaged" value={String(triaged.length)} hint="in this workspace" />
        <StatCard
          label="Awaiting review"
          value={String(awaiting.length)}
          hint="paused at generate_report"
          valueClassName="text-amber-600"
        />
        <StatCard label="Avg confidence" value={avgConfidence.toFixed(2)} hint="classifier self-score" />
        <StatCard
          label="Data gaps"
          value={String(dataGaps)}
          hint="lookups returning found=false"
          valueClassName="text-rose-600"
        />
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
          <h2 className="font-semibold text-slate-900">Category</h2>
          {Object.entries(categoryCounts).map(([label, count]) => (
            <BreakdownBar key={label} label={label} count={count} max={maxCategory} color="bg-blue-500" />
          ))}
          <p className="pt-2 text-xs text-slate-400">
            Taxonomy is fixed in the classifier prompt; unmatched text falls to general inquiry.
          </p>
        </div>
        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
          <h2 className="font-semibold text-slate-900">Urgency</h2>
          {Object.entries(urgencyCounts).map(([label, count]) => (
            <BreakdownBar
              key={label}
              label={label}
              count={count}
              max={maxUrgency}
              color={URGENCY_COLOR[label] ?? "bg-slate-400"}
            />
          ))}
          <p className="pt-2 text-xs text-slate-400">Abuse and data-loss reports are forced high regardless of tier.</p>
        </div>
        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
          <h2 className="font-semibold text-slate-900">Confidence</h2>
          {Object.entries(confidenceBuckets).map(([label, count]) => (
            <BreakdownBar
              key={label}
              label={label}
              count={count}
              max={maxConfidence}
              color={label === "below 0.60" ? "bg-rose-500" : "bg-blue-500"}
            />
          ))}
          <p className="pt-2 text-xs text-slate-400">
            Anything below 0.60 is routed to a human automatically — {confidenceBuckets["below 0.60"]} report(s) flagged
            so far.
          </p>
        </div>
      </div>
    </div>
  )
}
