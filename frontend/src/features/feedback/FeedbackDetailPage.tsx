import { useEffect, useState } from "react"
import { useParams } from "react-router-dom"
import {
  Attachment,
  FeedbackDetail,
  attachmentContentUrl,
  getFeedback,
  listAttachments,
  reviewFeedback,
} from "../../api/client"
import { useFeedbackStream } from "./useFeedbackStream"

export default function FeedbackDetailPage() {
  const { id } = useParams<{ id: string }>()
  const parsedId = id ? Number(id) : null
  const submissionId = parsedId !== null && Number.isInteger(parsedId) ? parsedId : null
  const { state } = useFeedbackStream(submissionId)
  const [attachments, setAttachments] = useState<Attachment[]>([])
  const [result, setResult] = useState<FeedbackDetail | null>(null)
  const [reviewing, setReviewing] = useState(false)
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
    listAttachments(submissionId).then((rows) => {
      if (!cancelled) setAttachments(rows)
    }).catch(() => {
      if (!cancelled) setAttachments([])
    })
    return () => {
      cancelled = true
    }
  }, [submissionId])

  async function decide(type: "approve" | "reject") {
    if (submissionId === null) return
    setReviewing(true)
    setError(null)
    try {
      const detail = await reviewFeedback(submissionId, { type })
      setResult(detail)
    } catch (err) {
      setError(err instanceof Error ? err.message : "failed to submit review")
    } finally {
      setReviewing(false)
    }
  }

  if (submissionId === null) {
    return <div className="max-w-2xl mx-auto">Feedback not found.</div>
  }

  return (
    <div className="max-w-2xl mx-auto space-y-6">
      <h1 className="text-2xl font-bold">Feedback #{submissionId}</h1>
      <p className="text-sm text-gray-600">Status: {result?.report ? result.status : state}</p>
      {error && <p className="text-sm text-red-600">{error}</p>}

      {attachments.length > 0 && (
        <div>
          <h2 className="font-semibold">Attachments</h2>
          <ul className="space-y-2">
            {attachments.map((attachment) => (
              <li key={attachment.id}>
                {attachment.mime_type.startsWith("image/") ? (
                  <img
                    src={submissionId ? attachmentContentUrl(submissionId, attachment.id) : ""}
                    alt={attachment.filename}
                    className="max-h-32 rounded border"
                  />
                ) : (
                  <span>{attachment.filename}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {state === "awaiting_review" && !result?.report && (
        <div className="flex gap-2">
          <button
            onClick={() => decide("approve")}
            disabled={reviewing}
            className="bg-green-600 text-white rounded px-4 py-2 disabled:opacity-50"
          >
            Approve
          </button>
          <button
            onClick={() => decide("reject")}
            disabled={reviewing}
            className="bg-red-600 text-white rounded px-4 py-2 disabled:opacity-50"
          >
            Reject
          </button>
        </div>
      )}

      {result?.report && (
        <div className="border rounded p-4 space-y-1">
          <p className="font-semibold">{result.report.summary}</p>
          <p>Category: {result.report.category}</p>
          <p>Urgency: {result.report.urgency}</p>
          <p>Suggested actions: {result.report.suggested_actions.join(", ")}</p>
        </div>
      )}
    </div>
  )
}
