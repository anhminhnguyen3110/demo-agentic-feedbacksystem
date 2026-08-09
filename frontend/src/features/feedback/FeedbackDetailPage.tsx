import { useEffect, useRef, useState } from "react"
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
import Spinner from "../../components/Spinner"
import Markdown from "../../components/Markdown"
import { relativeTime } from "../../lib/relativeTime"
import { TraceEntry, useFeedbackStream } from "./useFeedbackStream"

export default function FeedbackDetailPage() {
  const { id } = useParams<{ id: string }>()
  const parsedId = id ? Number(id) : null
  const submissionId = parsedId !== null && Number.isInteger(parsedId) ? parsedId : null
  const { state, events, pendingInterrupt, clearPendingInterrupt, syncStatus } = useFeedbackStream(submissionId)
  const { refresh } = useOutletContext<LayoutContext>()
  const [attachments, setAttachments] = useState<Attachment[]>([])
  const [actions, setActions] = useState<AgentAction[]>([])
  const [result, setResult] = useState<FeedbackDetail | null>(null)
  const [reviewing, setReviewing] = useState(false)
  const [note, setNote] = useState("")
  const [error, setError] = useState<string | null>(null)
  const reportRef = useRef<HTMLDivElement>(null)
  const scrolledToReportRef = useRef(false)

  async function reloadSubmission(id: number, shouldApply: () => boolean = () => true): Promise<FeedbackDetail> {
    const detail = await getFeedback(id)
    if (shouldApply()) {
      setResult(detail)
      setActions(await listAgentActions(id).catch(() => []))
    }
    return detail
  }

  useEffect(() => {
    if (submissionId === null) return
    let cancelled = false
    setError(null)
    reloadSubmission(submissionId, () => !cancelled).catch((err) => {
      if (!cancelled) setError(err instanceof Error ? err.message : "failed to load feedback")
    })
    listAttachments(submissionId)
      .then((rows) => {
        if (!cancelled) setAttachments(rows)
      })
      .catch(() => {
        if (!cancelled) setAttachments([])
      })
    return () => {
      cancelled = true
    }
  }, [submissionId, state])

  useEffect(() => {
    if (state !== "idle") refresh()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state])

  useEffect(() => {
    if (result?.report && !scrolledToReportRef.current) {
      scrolledToReportRef.current = true
      reportRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" })
    }
  }, [result])

  async function decide(type: "approve" | "reject" | "respond") {
    if (submissionId === null || reviewing) return
    setReviewing(true)
    setError(null)
    try {
      await reviewFeedback(submissionId, { type, message: note || undefined })
      clearPendingInterrupt()
      const detail = await reloadSubmission(submissionId)
      syncStatus(detail.status)
      setNote("")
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

  const liveStatus = state !== "idle" && state !== "streaming" && state !== "error" ? state : null
  const status = liveStatus ?? result?.status ?? "processing"
  const report = result?.report ?? null
  const pendingInterruptInfo = status === "awaiting_review" ? pendingInterrupt ?? result?.pending_interrupt ?? null : null
  const pendingGate = pendingInterruptInfo?.tool ?? null
  const awaitingDecision = pendingGate !== null

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex items-center gap-3">
        <Link
          to="/"
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50"
        >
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
              <h2 className="flex items-center gap-2 font-semibold text-slate-900">
                Agent trace
                {status === "processing" && <Spinner className="text-blue-600" />}
              </h2>
              <span className="text-xs text-slate-400">hover a step for the raw event · full detail in Langfuse</span>
            </div>
            <ol className="space-y-2 text-sm">
              {events.map((entry, index) => (
                <TraceStep key={index} index={index} entry={entry} />
              ))}
              {events.length === 0 && (
                <li className="flex items-center gap-2 text-slate-400">
                  <Spinner />
                  Waiting for the agent to start…
                </li>
              )}
            </ol>
          </div>

          {report && (
            <div
              ref={reportRef}
              className="animate-[fadeInUp_0.3s_ease-out] rounded-xl border border-slate-200 bg-white p-4"
            >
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
                  <Markdown text={report.summary} className="mt-1 text-sm text-slate-800" />
                </div>
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">Customer context</div>
                  <Markdown text={report.customer_context} className="mt-1 text-sm text-slate-800" />
                </div>
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                    Suggested next actions
                  </div>
                  <ol className="mt-1 space-y-1">
                    {report.suggested_actions.map((action, i) => (
                      <li key={i} className="flex gap-2 text-sm text-slate-800">
                        <span className="text-slate-400">{String(i + 1).padStart(2, "0")}</span>
                        <Markdown text={action} className="min-w-0 flex-1" />
                      </li>
                    ))}
                  </ol>
                </div>
              </div>
            </div>
          )}

          {awaitingDecision && pendingGate === "ask_customer_question" && (
            <div className="rounded-xl border border-amber-300 bg-amber-50 p-4">
              <div className="text-xs font-semibold uppercase tracking-wide text-amber-700">Human in the loop</div>
              <h3 className="mt-1 font-semibold text-slate-900">The agent needs more detail from the customer</h3>
              <p className="mt-1 text-sm text-slate-600">
                {String(pendingInterruptInfo?.args?.question ?? "The feedback is too vague to classify confidently.")}
              </p>
              <textarea
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Type the customer's answer here"
                rows={3}
                className="mt-3 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              <div className="mt-3 flex items-center gap-3">
                <button
                  onClick={() => decide("respond")}
                  disabled={reviewing || !note}
                  className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
                >
                  Submit answer
                </button>
                <button
                  onClick={() => decide("reject")}
                  disabled={reviewing}
                  className="rounded-lg border border-rose-300 px-4 py-2 text-sm font-semibold text-rose-600 disabled:opacity-50"
                >
                  Skip - proceed without an answer
                </button>
                {reviewing && <span className="text-xs text-slate-400">Resuming the paused agent run…</span>}
              </div>
            </div>
          )}

          {awaitingDecision && pendingGate !== "ask_customer_question" && (
            <div className="rounded-xl border border-amber-300 bg-amber-50 p-4">
              <div className="text-xs font-semibold uppercase tracking-wide text-amber-700">Human in the loop</div>
              <h3 className="mt-1 font-semibold text-slate-900">Your decision before anything is actioned</h3>
              <p className="mt-1 text-sm text-slate-600">
                {pendingGate === "generate_report"
                  ? "The run is paused at generate_report. Nothing reaches the customer until you approve."
                  : "The report is approved. The run is now paused at record_action — approve to commit it to the system of record."}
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
                  {pendingGate === "generate_report" ? "Approve report" : "Approve action"}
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
                <Markdown text={ref} />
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
                  <Markdown text={action.detail} className="mt-1" />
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

function humanizeKey(key: string): string {
  if (key === "model") return "Reasoning"
  return key
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[._]/g, " · ")
    .replace(/\s+/g, " ")
    .trim()
}

function summarizeValue(value: unknown): string {
  if (value === null || value === undefined) return ""
  if (typeof value === "string") return value
  if (typeof value !== "object") return String(value)
  const obj = value as Record<string, unknown>
  if (typeof obj.name === "string") return obj.name
  const keys = Object.keys(obj)
  if (keys.length === 0) return "done"
  return keys.map(humanizeKey).join(", ")
}

function traceColor(key: string): string {
  if (/humanintheloop/i.test(key)) return "text-amber-700"
  if (/skills/i.test(key)) return "text-purple-700"
  if (/memory/i.test(key)) return "text-indigo-700"
  if (/summar/i.test(key)) return "text-cyan-700"
  if (/patch/i.test(key)) return "text-slate-400"
  if (key === "model") return "text-blue-700"
  if (key === "tools") return "text-emerald-700"
  return "text-slate-700"
}

function extractMarkdownBody(value: unknown): string | null {
  if (!value || typeof value !== "object") return null
  const obj = value as Record<string, unknown>
  if (typeof obj.content === "string" && obj.content) return obj.content
  if (Array.isArray(obj.messages)) {
    const text = obj.messages
      .map((m) => (m && typeof m === "object" ? (m as Record<string, unknown>).content : null))
      .filter((c): c is string => typeof c === "string" && c.length > 0)
      .join("\n\n")
    return text || null
  }
  return null
}

function parseJson(text: string): Record<string, unknown> | null {
  try {
    return JSON.parse(text) as Record<string, unknown>
  } catch {
    return null
  }
}

function TraceStep({ index, entry }: { index: number; entry: TraceEntry }) {
  const number = <span className="text-slate-400">{String(index + 1).padStart(2, "0")}</span>

  if (entry.kind === "tokens") {
    return (
      <li className="flex animate-[fadeInUp_0.25s_ease-out] gap-3 border-b border-slate-50 pb-2 last:border-0">
        {number}
        <div className="min-w-0 flex-1">
          <span className="font-medium text-blue-700">Reasoning</span>
          <Markdown text={entry.text} className="italic text-slate-500" />
        </div>
      </li>
    )
  }

  if (entry.kind === "error") {
    const parsed = parseJson(entry.text)
    const message = (parsed?.error as string | undefined) ?? entry.text
    return (
      <li
        className="flex animate-[fadeInUp_0.25s_ease-out] gap-3 border-b border-slate-50 pb-2 last:border-0"
        title={entry.text}
      >
        {number}
        <span className="min-w-0 flex-1 text-rose-600">{message}</span>
      </li>
    )
  }

  let label = entry.text
  let color = "text-slate-700"
  let detail = ""
  let body: string | null = null
  let tooltip = entry.text
  const parsed = parseJson(entry.text)
  if (parsed) {
    const [key, value] = Object.entries(parsed)[0] ?? [undefined, undefined]
    if (key) {
      label = humanizeKey(key)
      color = traceColor(key)
      body = extractMarkdownBody(value)
      detail = body ? "" : summarizeValue(value)
      tooltip = JSON.stringify(parsed, null, 2)
    }
  }
  return (
    <li className="flex animate-[fadeInUp_0.25s_ease-out] gap-3 border-b border-slate-50 pb-2 last:border-0">
      {number}
      <div className="min-w-0 flex-1">
        <span className={`font-medium ${color}`} title={tooltip}>
          {label}
        </span>
        {detail && <span className="text-slate-400"> — {detail}</span>}
        {body && <Markdown text={body} className="mt-1 text-slate-600" />}
      </div>
    </li>
  )
}
