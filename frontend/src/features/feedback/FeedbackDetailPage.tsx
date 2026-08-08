import { useEffect, useState } from "react"
import { Link, useOutletContext, useParams } from "react-router-dom"
import {
  AgentAction,
  Attachment,
  FeedbackDetail,
  attachmentContentUrl,
  getFeedback,
  listAgentActions,
  listAttachments,
  reviewFeedback,
} from "../../api/client"
import { LayoutContext } from "../../components/Layout"
import StatusPill from "../../components/StatusPill"
import ConfidenceBar from "../../components/ConfidenceBar"
import { relativeTime } from "../../lib/relativeTime"
import { useFeedbackStream } from "./useFeedbackStream"

export default function FeedbackDetailPage() {
  const { id } = useParams<{ id: string }>()
  const parsedId = id ? Number(id) : null
  const submissionId = parsedId !== null && Number.isInteger(parsedId) ? parsedId : null
  const { state, events } = useFeedbackStream(submissionId)
  const { refresh } = useOutletContext<LayoutContext>()
  const [attachments, setAttachments] = useState<Attachment[]>([])
  const [actions, setActions] = useState<AgentAction[]>([])
  const [result, setResult] = useState<FeedbackDetail | null>(null)
  const [reviewing, setReviewing] = useState(false)
  const [note, setNote] = useState("")
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (submissionId === null) return
    let cancelled = false
    setError(null)
    getFeedback(submissionId)
      .then((detail) => {
        if (!cancelled) setResult(detail)
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "failed to load feedback")
      })
    listAttachments(submissionId)
      .then((rows) => {
        if (!cancelled) setAttachments(rows)
      })
      .catch(() => {
        if (!cancelled) setAttachments([])
      })
    listAgentActions(submissionId)
      .then((rows) => {
        if (!cancelled) setActions(rows)
      })
      .catch(() => {
        if (!cancelled) setActions([])
      })
    return () => {
      cancelled = true
    }
    // re-fetch once the stream reaches a terminal state, so the report/status show
    // up without a manual reload
  }, [submissionId, state])

  useEffect(() => {
    if (state !== "idle") refresh()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state])

  async function decide(type: "approve" | "reject") {
    if (submissionId === null || reviewing) return
    setReviewing(true)
    setError(null)
    try {
      const detail = await reviewFeedback(submissionId, { type, message: note || undefined })
      setResult(detail)
      refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : "failed to submit review")
    } finally {
      setReviewing(false)
    }
  }

  if (submissionId === null) {
    return <div className="mx-auto max-w-3xl">Feedback not found.</div>
  }

  // The live SSE state is more current than the last fetched `result` (e.g. the
  // interrupt event fires before a refetch completes), so it wins whenever it
  // reflects a real terminal/paused status; otherwise fall back to the fetched one.
  const liveStatus = state !== "idle" && state !== "streaming" && state !== "error" ? state : null
  const status = liveStatus ?? result?.status ?? "processing"
  const report = result?.report ?? null
  const awaitingDecision = status === "awaiting_review" && !report

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex items-center gap-3">
        <Link to="/" className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50">
          ← Inbox
        </Link>
        <span className="text-sm text-slate-500">
          #{submissionId} · {result?.channel ?? "…"} · {relativeTime(result?.created_at ?? null)}
        </span>
        <StatusPill status={status} />
      </div>

      {error && <p className="text-sm text-rose-600">{error}</p>}

      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">
          Submitted text · untrusted input
        </div>
        <p className="mt-2 text-sm text-slate-800">{result?.text}</p>
        {attachments.length > 0 && (
          <ul className="mt-3 flex flex-wrap gap-2">
            {attachments.map((attachment) => (
              <li key={attachment.id} className="text-xs">
                {attachment.mime_type.startsWith("image/") ? (
                  <img
                    src={attachmentContentUrl(submissionId, attachment.id)}
                    alt={attachment.filename}
                    className="h-16 w-16 rounded border border-slate-200 object-cover"
                  />
                ) : (
                  <a
                    href={attachmentContentUrl(submissionId, attachment.id)}
                    className="rounded border border-slate-200 px-2 py-1 text-blue-600 hover:underline"
                  >
                    {attachment.filename}
                  </a>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_320px]">
        <div className="space-y-6">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="font-semibold text-slate-900">Agent trace</h2>
              <span className="text-xs text-slate-400">tool steps only · full detail in Langfuse</span>
            </div>
            <ol className="space-y-2 text-sm">
              {events.map((raw, index) => (
                <TraceStep key={index} index={index} raw={raw} />
              ))}
              {events.length === 0 && <li className="text-slate-400">Waiting for the agent to start…</li>}
            </ol>
          </div>

          {report && (
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <h2 className="mb-3 font-semibold text-slate-900">Feedback report</h2>
              <div className="grid grid-cols-2 gap-4 border-b border-slate-100 pb-4 sm:grid-cols-4">
                <Stat label="Category" value={report.category} />
                <Stat label="Urgency" value={report.urgency} valueClassName="text-rose-600" />
                <Stat
                  label="Human review"
                  value={report.needs_human_review ? "required" : "not required"}
                  valueClassName={report.needs_human_review ? "text-amber-600" : "text-emerald-600"}
                />
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">Confidence</div>
                  <div className="mt-1">
                    <ConfidenceBar value={report.confidence} />
                  </div>
                </div>
              </div>
              <div className="space-y-4 pt-4">
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">Summary</div>
                  <p className="mt-1 text-sm text-slate-800">{report.summary}</p>
                </div>
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">Customer context</div>
                  <p className="mt-1 text-sm text-slate-800">{report.customer_context}</p>
                </div>
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                    Suggested next actions
                  </div>
                  <ol className="mt-1 space-y-1">
                    {report.suggested_actions.map((action, i) => (
                      <li key={i} className="flex gap-2 text-sm text-slate-800">
                        <span className="text-slate-400">{String(i + 1).padStart(2, "0")}</span>
                        {action}
                      </li>
                    ))}
                  </ol>
                </div>
              </div>
            </div>
          )}

          {awaitingDecision && (
            <div className="rounded-xl border border-amber-300 bg-amber-50 p-4">
              <div className="text-xs font-semibold uppercase tracking-wide text-amber-700">Human in the loop</div>
              <h3 className="mt-1 font-semibold text-slate-900">Your decision before anything is actioned</h3>
              <p className="mt-1 text-sm text-slate-600">
                The run is paused at generate_report. Nothing reaches the customer until you approve.
              </p>
              <textarea
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Note for the audit trail (optional)"
                rows={3}
                className="mt-3 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              <div className="mt-3 flex items-center gap-3">
                <button
                  onClick={() => decide("approve")}
                  disabled={reviewing}
                  className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
                >
                  Approve report
                </button>
                <button
                  onClick={() => decide("reject")}
                  disabled={reviewing}
                  className="rounded-lg border border-rose-300 px-4 py-2 text-sm font-semibold text-rose-600 disabled:opacity-50"
                >
                  Reject & reroute
                </button>
                {reviewing && <span className="text-xs text-slate-400">Resuming the paused agent run…</span>}
              </div>
            </div>
          )}
        </div>

        <aside className="space-y-3">
          <div className="text-xs font-semibold uppercase tracking-wide text-blue-600">Grounded in</div>
          <p className="text-xs text-slate-400">
            Every claim in the report is grounded in the retrieved policy/guideline data below.
          </p>
          {report?.policy_references.length ? (
            report.policy_references.map((ref, i) => (
              <div key={i} className="rounded-lg border border-slate-200 bg-white p-3 text-sm text-slate-700">
                {ref}
              </div>
            ))
          ) : (
            <p className="text-sm text-slate-400">No evidence retrieved yet.</p>
          )}

          {actions.length > 0 && (
            <>
              <div className="pt-3 text-xs font-semibold uppercase tracking-wide text-emerald-700">
                Committed actions
              </div>
              <p className="text-xs text-slate-400">
                {result?.auto_mode
                  ? "Written to the system of record by the agent, unattended (auto mode)."
                  : "Written to the system of record by the agent, after human approval."}
              </p>
              {actions.map((action) => (
                <div
                  key={action.id}
                  className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-slate-700"
                >
                  <div className="font-medium text-emerald-800">{action.action_type}</div>
                  <p className="mt-1">{action.detail}</p>
                  {action.policy_reference && (
                    <p className="mt-1 text-xs text-slate-500">via {action.policy_reference}</p>
                  )}
                </div>
              ))}
            </>
          )}
        </aside>
      </div>
    </div>
  )
}

function Stat({ label, value, valueClassName }: { label: string; value: string; valueClassName?: string }) {
  return (
    <div>
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">{label}</div>
      <div className={`mt-1 text-sm font-semibold text-slate-900 ${valueClassName ?? ""}`}>{value}</div>
    </div>
  )
}

function TraceStep({ index, raw }: { index: number; raw: string }) {
  let preview = raw
  try {
    preview = JSON.stringify(JSON.parse(raw))
  } catch {
    // not JSON, show as-is
  }
  return (
    <li className="flex gap-3 border-b border-slate-50 pb-2 last:border-0">
      <span className="text-slate-400">{String(index + 1).padStart(2, "0")}</span>
      <span className="min-w-0 flex-1 truncate font-mono text-xs text-slate-600">{preview}</span>
    </li>
  )
}
