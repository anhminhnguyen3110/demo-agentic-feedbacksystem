import Spinner from "./Spinner"

const STATUS_STYLES: Record<string, string> = {
  completed: "bg-emerald-100 text-emerald-700",
  awaiting_review: "bg-amber-100 text-amber-700",
  processing: "bg-blue-100 text-blue-700",
  queued: "bg-slate-100 text-slate-600",
  failed: "bg-rose-100 text-rose-700",
  rejected: "bg-rose-100 text-rose-700",
}

const STATUS_LABELS: Record<string, string> = {
  awaiting_review: "awaiting review",
}

export default function StatusPill({ status }: { status: string }) {
  const style = STATUS_STYLES[status] ?? "bg-slate-100 text-slate-600"
  const label = STATUS_LABELS[status] ?? status
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${style}`}>
      {status === "processing" && <Spinner />}
      {label}
      {status === "awaiting_review" && <span aria-hidden="true">⚠</span>}
    </span>
  )
}
