import { useEffect, useState } from "react"

export type StreamState = "idle" | "streaming" | "awaiting_review" | "done" | "error"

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
      const data = JSON.parse(e.data) as { status: string }
      setState(data.status === "awaiting_review" ? "awaiting_review" : "done")
    })
    source.addEventListener("done", (e) => {
      setEvents((prev) => [...prev, e.data])
      setState("done")
    })
    source.onerror = () => setState("error")

    return () => source.close()
  }, [submissionId])

  return { state, events }
}
