import { useRef, useState } from "react"
import { useOutletContext } from "react-router-dom"
import { LayoutContext } from "../../components/Layout"
import { relativeTime } from "../../lib/relativeTime"
import { runBatch, submitFeedback } from "../../api/client"

export default function UntriagedQueuePage() {
  const { items, loading, refresh } = useOutletContext<LayoutContext>()
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const queued = items.filter((item) => item.status === "queued")

  function toggle(id: number) {
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function toggleAll() {
    setSelected(selected.size === queued.length ? new Set() : new Set(queued.map((item) => item.id)))
  }

  async function runSelected() {
    if (selected.size === 0 || running) return
    setRunning(true)
    setError(null)
    try {
      await runBatch(Array.from(selected))
      setSelected(new Set())
      refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : "batch run failed")
    } finally {
      setRunning(false)
    }
  }

  async function importCsv(file: File) {
    const text = await file.text()
    const rows = text
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean)
    for (const row of rows) {
      const [customerId, channel, ...rest] = row.split(",")
      const feedbackText = rest.join(",").trim()
      if (!feedbackText) continue
      const formData = new FormData()
      if (customerId) formData.append("customer_id", customerId.trim())
      formData.append("channel", (channel ?? "email").trim())
      formData.append("text", feedbackText)
      await submitFeedback(formData).catch(() => {})
    }
    refresh()
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Untriaged queue</h1>
          <p className="mt-1 max-w-2xl text-sm text-slate-500">
            Submissions that arrived through the channels and have not been through the agent yet. Pick the ones to
            run — the agent triages them one after another and the rollup lands underneath.
          </p>
        </div>
        <button
          onClick={() => fileInputRef.current?.click()}
          className="flex items-center gap-2 rounded-lg border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
        >
          ↓ Import CSV
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,text/csv,text/plain"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) void importCsv(file)
            e.target.value = ""
          }}
        />
      </div>

      {error && <p className="text-sm text-rose-600">{error}</p>}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-3 text-sm">
          <label className="flex items-center gap-2 font-medium text-slate-700">
            <input
              type="checkbox"
              checked={queued.length > 0 && selected.size === queued.length}
              onChange={toggleAll}
            />
            Select all
            <span className="text-slate-400">{queued.length} untriaged</span>
          </label>
          <div className="flex items-center gap-3">
            <span className="text-slate-500">
              {selected.size === 0 ? "nothing selected" : `${selected.size} selected`}
            </span>
            <button
              onClick={runSelected}
              disabled={selected.size === 0 || running}
              className="rounded-lg bg-slate-800 px-4 py-1.5 text-sm font-semibold text-white disabled:opacity-40"
            >
              {running ? "Running…" : "Run agent"}
            </button>
          </div>
        </div>
        {!loading &&
          queued.map((item) => (
            <label
              key={item.id}
              className="flex cursor-pointer items-start gap-3 border-b border-slate-100 px-4 py-3 last:border-0 hover:bg-slate-50"
            >
              <input
                type="checkbox"
                checked={selected.has(item.id)}
                onChange={() => toggle(item.id)}
                className="mt-1"
              />
              <span className="w-24 shrink-0 text-xs text-slate-400">{relativeTime(item.created_at)}</span>
              <span className="w-48 shrink-0">
                <div className="text-sm text-slate-800">
                  {item.customer_email ?? (item.customer_id ? `unknown id ${item.customer_id}` : "no customer id")}
                </div>
                <div className="text-xs text-slate-400">{item.channel}</div>
              </span>
              <span className="min-w-0 flex-1 truncate text-sm text-slate-700">{item.text}</span>
              <span className="shrink-0 text-xs text-slate-400">untriaged</span>
            </label>
          ))}
        {!loading && queued.length === 0 && (
          <div className="px-4 py-8 text-center text-sm text-slate-400">Queue is empty.</div>
        )}
      </div>
    </div>
  )
}
