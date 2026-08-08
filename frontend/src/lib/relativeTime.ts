export function relativeTime(iso: string | null): string {
  if (!iso) return ""
  // The backend serializes naive (timezone-less) UTC timestamps; without a "Z" or
  // offset suffix, `new Date(...)` parses them as local time instead of UTC.
  const utcIso = /[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`
  const diffMs = Date.now() - new Date(utcIso).getTime()
  const minutes = Math.round(diffMs / 60000)
  if (minutes < 1) return "just now"
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} h ago`
  const days = Math.round(hours / 24)
  return `${days} d ago`
}
