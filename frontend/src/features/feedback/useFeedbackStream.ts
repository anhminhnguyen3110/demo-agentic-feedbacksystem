import { useEffect, useState } from "react"

export type StreamState = "idle" | "streaming" | "awaiting_review" | "completed" | "failed" | "rejected" | "error"

// "step" = a structured updates-mode event (tool/middleware ran); "tokens" = accumulated
// text from the model's streamed reply, coalesced into one growing entry per turn instead
// of one entry per token so the trace stays readable.
export type TraceEntry = { kind: "step" | "tokens" | "error"; text: string }

const KNOWN_STATUSES: StreamState[] = ["awaiting_review", "completed", "failed", "rejected"]

function extractTokenText(raw: string): string {
  try {
    const parsed = JSON.parse(raw) as { text?: string }
    return parsed.text ?? ""
  } catch {
    return ""
  }
}

export function useFeedbackStream(submissionId: number | null) {
  const [state, setState] = useState<StreamState>("idle")
  const [events, setEvents] = useState<TraceEntry[]>([])

  useEffect(() => {
    if (submissionId === null) return
    setState("streaming")
    setEvents([])
    const source = new EventSource(`/api/v1/feedback/${submissionId}/stream`)

    source.addEventListener("updates", (e) => setEvents((prev) => [...prev, { kind: "step", text: e.data }]))
    source.addEventListener("messages", (e) => {
      const token = extractTokenText(e.data)
      if (!token) return
      setEvents((prev) => {
        const last = prev[prev.length - 1]
        if (last?.kind === "tokens") return [...prev.slice(0, -1), { kind: "tokens", text: last.text + token }]
        return [...prev, { kind: "tokens", text: token }]
      })
    })
    source.addEventListener("interrupt", () => setState("awaiting_review"))
    source.addEventListener("status", (e) => {
      try {
        const data = JSON.parse(e.data) as { status: string }
        setState(KNOWN_STATUSES.includes(data.status as StreamState) ? (data.status as StreamState) : "error")
      } catch {
        setState("error")
      }
    })
    // The final report is rendered from its own "Feedback report" card once fetched -
    // no need to also duplicate the whole report JSON as a trace line.
    source.addEventListener("done", () => setState("completed"))
    // The server sends named "error" events on real failures (MessageEvent, has `data`);
    // the browser also dispatches a plain "error" event on transient connection drops that
    // it auto-retries (no `data`) — only the former, or a permanently closed connection, is fatal.
    source.addEventListener("error", (e) => {
      if ("data" in e) {
        setEvents((prev) => [...prev, { kind: "error", text: (e as MessageEvent).data }])
        setState("error")
      } else if (source.readyState === EventSource.CLOSED) {
        setState("error")
      }
    })

    return () => source.close()
  }, [submissionId])

  return { state, events }
}
