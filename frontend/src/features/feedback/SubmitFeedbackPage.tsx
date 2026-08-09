import { FormEvent, useState } from "react"
import { useNavigate } from "react-router-dom"
import { submitFeedback } from "../../api/client"
import { SAMPLE_RUNS, SampleRun } from "./sampleRuns"

export default function SubmitFeedbackPage() {
  const navigate = useNavigate()
  const [customerId, setCustomerId] = useState("")
  const [channel, setChannel] = useState("email")
  const [text, setText] = useState("")
  const [file, setFile] = useState<File | null>(null)
  const [autoMode, setAutoMode] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  function applySample(sample: SampleRun) {
    setCustomerId(sample.customerId)
    setChannel(sample.channel)
    setText(sample.text)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting) return
    setError(null)
    setSubmitting(true)
    const formData = new FormData()
    if (customerId) formData.append("customer_id", customerId)
    formData.append("channel", channel)
    formData.append("text", text)
    formData.append("auto_mode", String(autoMode))
    if (file) formData.append("files", file)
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
    <div className="mx-auto max-w-6xl">
      <h1 className="text-2xl font-bold text-slate-900">New feedback</h1>
      <p className="mt-1 max-w-2xl text-sm text-slate-500">
        The agent classifies the text, looks up the customer record, the CS guideline for that category and the policies
        that apply, then drafts a report. Attachments are read into its context.
      </p>
      <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-[1fr_320px]">
        <form onSubmit={handleSubmit} className="space-y-4 rounded-xl border border-slate-200 bg-white p-6">
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label htmlFor="customer_id" className="block text-sm font-medium text-slate-700">
                Customer ID
              </label>
              <input
                id="customer_id"
                type="number"
                value={customerId}
                onChange={(e) => setCustomerId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="channel" className="block text-sm font-medium text-slate-700">
                Channel
              </label>
              <select
                id="channel"
                value={channel}
                onChange={(e) => setChannel(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              >
                <option value="email">email</option>
                <option value="chat">chat</option>
                <option value="phone">phone</option>
                <option value="web_form">web_form</option>
                <option value="social">social</option>
                <option value="app_store">app_store</option>
              </select>
            </div>
          </div>
          <div>
            <label htmlFor="text" className="block text-sm font-medium text-slate-700">
              Feedback text
            </label>
            <textarea
              id="text"
              required
              rows={6}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Paste the customer's words verbatim."
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="evidence" className="block text-sm font-medium text-slate-700">
              Evidence
            </label>
            <label
              htmlFor="evidence"
              className="mt-1 flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-slate-300 px-4 py-6 text-center text-sm text-slate-500 hover:border-blue-400"
            >
              <span>
                {file
                  ? file.name
                  : "Screenshots (PNG, JPEG) or a PDF — both are read into text before the agent sees them"}
              </span>
              <input
                id="evidence"
                type="file"
                accept="image/png,image/jpeg,application/pdf,text/plain"
                className="hidden"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </label>
          </div>
          <label className="flex items-start gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <input
              id="auto_mode"
              type="checkbox"
              checked={autoMode}
              onChange={(e) => setAutoMode(e.target.checked)}
              className="mt-0.5"
            />
            <span className="text-sm">
              <span className="font-medium text-slate-800">Auto mode</span>
              <span className="block text-xs text-slate-500">
                Run unattended — the agent drafts the report and commits the action without pausing for approval. Shell
                access stays human-gated either way.
              </span>
            </span>
          </label>
          {error && <p className="text-sm text-rose-600">{error}</p>}
          <button
            type="submit"
            disabled={submitting || !text}
            className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
          >
            {submitting ? "Running…" : "Run the agent"}
          </button>
        </form>
        <aside className="space-y-3">
          <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Sample runs</h2>
          {SAMPLE_RUNS.map((sample) => (
            <button
              key={sample.label}
              type="button"
              onClick={() => applySample(sample)}
              className="block w-full rounded-lg border border-slate-200 bg-white p-3 text-left hover:border-blue-300"
            >
              <div className="text-xs font-semibold uppercase tracking-wide text-blue-600">{sample.label}</div>
              <p className="mt-1 line-clamp-2 text-sm text-slate-700">{sample.text}</p>
              <div className="mt-1 text-xs text-slate-400">
                customer {sample.customerId} · {sample.channel}
              </div>
            </button>
          ))}
        </aside>
      </div>
    </div>
  )
}
