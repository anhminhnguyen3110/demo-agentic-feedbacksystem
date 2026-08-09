const BASE = "/api/v1"

export type FeedbackReport = {
  summary: string
  category: string
  urgency: string
  customer_context: string
  policy_references: string[]
  suggested_actions: string[]
  confidence: number
  needs_human_review: boolean
}

export type PendingInterrupt = {
  tool: string
  args: Record<string, unknown>
}

export type FeedbackDetail = {
  id: number
  status: string
  report: FeedbackReport | null
  created_at: string | null
  channel: string | null
  text: string | null
  customer_id: number | null
  customer_email: string | null
  category: string | null
  urgency: string | null
  confidence: number | null
  auto_mode: boolean
  pending_interrupt: PendingInterrupt | null
}

export type AgentAction = {
  id: number
  action_type: string
  detail: string
  policy_reference: string | null
  created_at: string | null
}

export type BatchRunResponse = {
  results: { id: number; status: string }[]
  rollup: Record<string, number>
}

export type Attachment = {
  id: number
  filename: string
  mime_type: string
  extracted_text: string | null
}

export type ReviewDecision = {
  type: "approve" | "edit" | "reject" | "respond"
  edited_action?: { name: string; args: Record<string, unknown> }
  message?: string
}

async function parseOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    throw new Error(await res.text())
  }
  return res.json() as Promise<T>
}

export async function submitFeedback(formData: FormData): Promise<{ id: number; status: string }> {
  const res = await fetch(`${BASE}/feedback`, { method: "POST", body: formData })
  return parseOrThrow(res)
}

export async function getFeedback(id: number): Promise<FeedbackDetail> {
  const res = await fetch(`${BASE}/feedback/${id}`)
  return parseOrThrow(res)
}

export async function listAgentActions(id: number): Promise<AgentAction[]> {
  const res = await fetch(`${BASE}/feedback/${id}/actions`)
  return parseOrThrow(res)
}

export async function listFeedback(): Promise<FeedbackDetail[]> {
  const res = await fetch(`${BASE}/feedback`)
  return parseOrThrow(res)
}

export async function runBatch(submissionIds: number[]): Promise<BatchRunResponse> {
  const res = await fetch(`${BASE}/feedback/batch-run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ submission_ids: submissionIds }),
  })
  return parseOrThrow(res)
}

export async function listAttachments(id: number): Promise<Attachment[]> {
  const res = await fetch(`${BASE}/feedback/${id}/attachments`)
  return parseOrThrow(res)
}

export function attachmentContentUrl(submissionId: number, attachmentId: number): string {
  return `${BASE}/feedback/${submissionId}/attachments/${attachmentId}/content`
}

export async function reviewFeedback(id: number, decision: ReviewDecision): Promise<FeedbackDetail> {
  const res = await fetch(`${BASE}/feedback/${id}/review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(decision),
  })
  return parseOrThrow(res)
}
