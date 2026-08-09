import { useEffect, useState } from "react"
import { PendingInterrupt } from "../../api/client"

export type StreamState = "idle" | "streaming" | "awaiting_review" | "completed" | "failed" | "rejected" | "error"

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
  const [pendingInterrupt, setPendingInterrupt] = useState<PendingInterrupt | null>(null)

  useEffect(() => {
    if (submissionId === null) return
    setState("streaming")
    setEvents([])
    setPendingInterrupt(null)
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
    source.addEventListener("interrupt", (e) => {
      setState("awaiting_review")
      try {
        const data = JSON.parse(e.data) as Partial<PendingInterrupt>
        setPendingInterrupt(data.tool ? { tool: data.tool, args: data.args ?? {} } : null)
      } catch {
        setPendingInterrupt(null)
      }
    })
    source.addEventListener("status", (e) => {
      try {
        const data = JSON.parse(e.data) as { status: string }
        setState(KNOWN_STATUSES.includes(data.status as StreamState) ? (data.status as StreamState) : "error")
      } catch {
        setState("error")
      }
    })
    source.addEventListener("done", () => setState("completed"))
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

  function clearPendingInterrupt(): void {
    setPendingInterrupt(null)
  }

  function syncStatus(status: string): void {
    setState(KNOWN_STATUSES.includes(status as StreamState) ? (status as StreamState) : "error")
  }

  return { state, events, pendingInterrupt, clearPendingInterrupt, syncStatus }
}
