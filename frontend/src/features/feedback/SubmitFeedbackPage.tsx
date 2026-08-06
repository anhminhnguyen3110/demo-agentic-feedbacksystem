import { FormEvent, useState } from "react"
import { useNavigate } from "react-router-dom"
import { submitFeedback } from "../../api/client"

export default function SubmitFeedbackPage() {
  const navigate = useNavigate()
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setSubmitting(true)
    const formData = new FormData(event.currentTarget)
    try {
      const result = await submitFeedback(formData)
      navigate(`/feedback/${result.id}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : "submission failed")
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="max-w-lg mx-auto">
      <h1 className="text-2xl font-bold mb-4">Submit Feedback</h1>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label htmlFor="channel" className="block text-sm font-medium">
            Channel
          </label>
          <select id="channel" name="channel" defaultValue="email" className="mt-1 border rounded px-2 py-1 w-full">
            <option value="email">Email</option>
            <option value="chat">Chat</option>
            <option value="phone">Phone</option>
          </select>
        </div>
        <div>
          <label htmlFor="customer_id" className="block text-sm font-medium">
            Customer ID (optional)
          </label>
          <input id="customer_id" name="customer_id" type="number" className="mt-1 border rounded px-2 py-1 w-full" />
        </div>
        <div>
          <label htmlFor="text" className="block text-sm font-medium">
            Feedback Text
          </label>
          <textarea id="text" name="text" required rows={5} className="mt-1 border rounded px-2 py-1 w-full" />
        </div>
        <div>
          <label htmlFor="files" className="block text-sm font-medium">
            Attachment (image, PDF, or text file)
          </label>
          <input id="files" name="files" type="file" accept="image/png,image/jpeg,application/pdf,text/plain" className="mt-1 w-full" />
        </div>
        {error && <p className="text-red-600 text-sm">{error}</p>}
        <button
          type="submit"
          disabled={submitting}
          className="bg-blue-600 text-white rounded px-4 py-2 disabled:opacity-50"
        >
          Submit
        </button>
      </form>
    </div>
  )
}
