import { useOutletContext } from "react-router-dom"
import { useNavigate } from "react-router-dom"
import { LayoutContext } from "../../components/Layout"
import StatusPill from "../../components/StatusPill"
import ConfidenceBar from "../../components/ConfidenceBar"
import { relativeTime } from "../../lib/relativeTime"

const URGENCY_COLOR: Record<string, string> = {
  high: "text-rose-600 font-medium",
  medium: "text-amber-600 font-medium",
  low: "text-slate-500",
}

export default function InboxPage() {
  const { items, loading, error } = useOutletContext<LayoutContext>()
  const navigate = useNavigate()
  const triaged = items.filter((item) => item.status !== "queued")
  const awaitingCount = triaged.filter((item) => item.status === "awaiting_review").length

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Inbox</h1>
          <p className="mt-1 text-sm text-slate-500">
            Every submission the agent has triaged. Rows with a flag are paused for your decision.
          </p>
        </div>
        <button
          onClick={() => navigate("/new")}
          className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
        >
          + New feedback
        </button>
      </div>

      {error && <p className="text-sm text-rose-600">{error}</p>}
      {loading && <p className="text-sm text-slate-500">Loading…</p>}

      {!loading && (
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-3 font-medium">ID</th>
                <th className="px-4 py-3 font-medium">Received</th>
                <th className="px-4 py-3 font-medium">Feedback</th>
                <th className="px-4 py-3 font-medium">Category</th>
                <th className="px-4 py-3 font-medium">Urgency</th>
                <th className="px-4 py-3 font-medium">Confidence</th>
                <th className="px-4 py-3 font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {triaged.map((item) => (
                <tr
                  key={item.id}
                  onClick={() => navigate(`/feedback/${item.id}`)}
                  className="cursor-pointer border-b border-slate-100 last:border-0 hover:bg-slate-50"
                >
                  <td className="px-4 py-3 font-mono text-slate-500">#{item.id}</td>
                  <td className="px-4 py-3 whitespace-nowrap text-slate-500">{relativeTime(item.created_at)}</td>
                  <td className="max-w-sm px-4 py-3">
                    <div className="truncate text-slate-800">{item.text}</div>
                    <div className="text-xs text-slate-400">
                      {item.customer_email ?? (item.customer_id ? `unknown id ${item.customer_id}` : "no customer id")}{" "}
                      · {item.channel}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-slate-700">{item.category ?? "—"}</td>
                  <td className={`px-4 py-3 ${item.urgency ? URGENCY_COLOR[item.urgency] : "text-slate-400"}`}>
                    {item.urgency ?? "—"}
                  </td>
                  <td className="px-4 py-3">
                    {item.confidence !== null ? <ConfidenceBar value={item.confidence} /> : "—"}
                  </td>
                  <td className="px-4 py-3">
                    <StatusPill status={item.status} />
                  </td>
                </tr>
              ))}
              {triaged.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-slate-400">
                    Nothing triaged yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      <p className="text-xs text-slate-400">
        {triaged.length} triaged · {awaitingCount} awaiting a decision
      </p>
    </div>
  )
}
