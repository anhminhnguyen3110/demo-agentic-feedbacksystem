import { useCallback, useEffect, useState } from "react"
import { NavLink, Outlet } from "react-router-dom"
import { FeedbackDetail, listFeedback } from "../api/client"

export type LayoutContext = {
  items: FeedbackDetail[]
  loading: boolean
  error: string | null
  refresh: () => void
}

type NavItemProps = {
  to: string
  label: string
  count?: number
}

function NavItem({ to, label, count }: NavItemProps) {
  return (
    <NavLink
      to={to}
      end={to === "/"}
      className={({ isActive }) =>
        `flex items-center justify-between rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
          isActive ? "bg-blue-600 text-white" : "text-slate-600 hover:bg-slate-100"
        }`
      }
    >
      <span>{label}</span>
      {count !== undefined && (
        <span
          className={`rounded-full px-2 py-0.5 text-xs font-semibold ${
            count > 0 ? "bg-white/20" : "text-slate-400"
          }`}
        >
          {count}
        </span>
      )}
    </NavLink>
  )
}

export default function Layout() {
  const [items, setItems] = useState<FeedbackDetail[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [version, setVersion] = useState(0)

  const refresh = useCallback(() => setVersion((v) => v + 1), [])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    listFeedback()
      .then((data) => {
        if (!cancelled) {
          setItems(data)
          setError(null)
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "failed to load feedback")
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [version])

  const queueCount = items.filter((item) => item.status === "queued").length
  const inboxCount = items.length - queueCount
  const context: LayoutContext = { items, loading, error, refresh }

  return (
    <div className="flex min-h-screen bg-slate-50">
      <aside className="w-64 shrink-0 border-r border-slate-200 bg-white p-4">
        <div className="mb-6 flex items-center gap-3 px-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-full border border-blue-200 text-blue-600">
            <svg viewBox="0 0 24 24" fill="none" className="h-5 w-5">
              <circle cx="12" cy="8" r="3.2" stroke="currentColor" strokeWidth="1.6" />
              <path d="M5 20c1.2-4 4-6 7-6s5.8 2 7 6" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
            </svg>
          </div>
          <div>
            <div className="text-sm font-semibold text-slate-900">Triage</div>
            <div className="text-xs text-slate-500">Customer feedback agent</div>
          </div>
        </div>
        <nav className="space-y-1">
          <NavItem to="/" label="Inbox" count={inboxCount} />
          <NavItem to="/new" label="New feedback" />
          <NavItem to="/queue" label="Untriaged queue" count={queueCount} />
          <NavItem to="/dashboard" label="Dashboard" />
        </nav>
      </aside>
      <main className="min-w-0 flex-1 p-8">
        <Outlet context={context} />
      </main>
    </div>
  )
}
