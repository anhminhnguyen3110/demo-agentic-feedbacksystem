import { useEffect, useState } from "react"

export type StreamState = "idle" | "streaming" | "awaiting_review" | "completed" | "failed" | "rejected" | "error"

const KNOWN_STATUSES: StreamState[] = ["awaiting_review", "completed", "failed", "rejected"]

export function useFeedbackStream(submissionId: number | null) {
  const [state, setState] = useState<StreamState>("idle")
  const [events, setEvents] = useState<string[]>([])

  useEffect(() => {
    if (submissionId === null) return
    setState("streaming")
    setEvents([])
    const source = new EventSource(`/api/v1/feedback/${submissionId}/stream`)

    source.addEventListener("updates", (e) => setEvents((prev) => [...prev, e.data]))
    source.addEventListener("messages", (e) => setEvents((prev) => [...prev, e.data]))
    source.addEventListener("interrupt", () => setState("awaiting_review"))
    source.addEventListener("status", (e) => {
      try {
        const data = JSON.parse(e.data) as { status: string }
        setState(KNOWN_STATUSES.includes(data.status as StreamState) ? (data.status as StreamState) : "error")
      } catch {
        setState("error")
      }
    })
    source.addEventListener("done", (e) => {
      setEvents((prev) => [...prev, e.data])
      setState("completed")
    })
    // The server sends named "error" events on real failures (MessageEvent, has `data`);
    // the browser also dispatches a plain "error" event on transient connection drops that
    // it auto-retries (no `data`) — only the former, or a permanently closed connection, is fatal.
    source.addEventListener("error", (e) => {
      if ("data" in e) {
        setEvents((prev) => [...prev, (e as MessageEvent).data])
        setState("error")
      } else if (source.readyState === EventSource.CLOSED) {
        setState("error")
      }
    })

    return () => source.close()
  }, [submissionId])

  return { state, events }
}
