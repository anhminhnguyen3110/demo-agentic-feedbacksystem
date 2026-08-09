import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter, Outlet, Route, Routes } from "react-router-dom"
import { afterEach, describe, expect, it, vi } from "vitest"
import { MockEventSource } from "../../testutils/MockEventSource"
import { LayoutContext } from "../../components/Layout"
import FeedbackDetailPage from "./FeedbackDetailPage"

vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client")
  return {
    ...actual,
    getFeedback: vi.fn().mockResolvedValue(baseDetail({ status: "processing", report: null })),
    listAttachments: vi.fn().mockResolvedValue([]),
    reviewFeedback: vi.fn(),
  }
})

import { getFeedback, reviewFeedback } from "../../api/client"
import type { FeedbackDetail } from "../../api/client"

function baseDetail(overrides: Partial<FeedbackDetail>): FeedbackDetail {
  return {
    id: 42,
    status: "processing",
    report: null,
    created_at: new Date().toISOString(),
    channel: "email",
    text: "sample feedback",
    customer_id: 1,
    customer_email: "carla.reyes@example.com",
    category: null,
    urgency: null,
    confidence: null,
    auto_mode: false,
    pending_interrupt: null,
    ...overrides,
  }
}

const testContext: LayoutContext = { items: [], loading: false, error: null, refresh: () => {} }

function TestLayout() {
  return <Outlet context={testContext} />
}

function renderAt(id: string) {
  return render(
    <MemoryRouter initialEntries={[`/feedback/${id}`]}>
      <Routes>
        <Route element={<TestLayout />}>
          <Route path="/feedback/:id" element={<FeedbackDetailPage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  )
}

describe("FeedbackDetailPage", () => {
  afterEach(() => {
    MockEventSource.instances = []
    vi.unstubAllGlobals()
    vi.clearAllMocks()
  })

  it("shows review actions when the stream pauses for interrupt, and submits a decision", async () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    vi.mocked(reviewFeedback).mockResolvedValue(baseDetail({ status: "awaiting_review", report: null }))
    vi.mocked(getFeedback).mockResolvedValueOnce(baseDetail({ status: "processing", report: null })).mockResolvedValue(
      baseDetail({
        status: "completed",
        report: {
          summary: "done",
          category: "billing_complaint",
          urgency: "medium",
          customer_context: "x",
          policy_references: [],
          suggested_actions: [],
          confidence: 0.9,
          needs_human_review: false,
        },
      }),
    )

    renderAt("42")

    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1))
    MockEventSource.instances[0].emit("interrupt", JSON.stringify({ tool: "generate_report", args: {} }))

    const approveButton = await screen.findByRole("button", { name: /approve report/i })
    const user = userEvent.setup()
    await user.click(approveButton)

    await waitFor(() => expect(reviewFeedback).toHaveBeenCalledWith(42, { type: "approve" }))
    expect(await screen.findByText(/done/i)).toBeInTheDocument()
  })

  it("shows an approve-action control for the second HITL gate (record_action), not just the first", async () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { getFeedback } = await import("../../api/client")
    vi.mocked(getFeedback).mockResolvedValue(
      baseDetail({
        status: "awaiting_review",
        pending_interrupt: { tool: "record_action", args: {} },
        report: {
          summary: "already drafted",
          category: "billing_complaint",
          urgency: "medium",
          customer_context: "x",
          policy_references: [],
          suggested_actions: [],
          confidence: 0.9,
          needs_human_review: false,
        },
      }),
    )
    vi.mocked(reviewFeedback).mockResolvedValue(baseDetail({ status: "completed" }))

    renderAt("44")

    const approveButton = await screen.findByRole("button", { name: /approve action/i })
    const user = userEvent.setup()
    await user.click(approveButton)

    await waitFor(() => expect(reviewFeedback).toHaveBeenCalledWith(44, { type: "approve" }))
  })

  it("shows the clarifying question and submits the customer's answer as a respond decision", async () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { getFeedback } = await import("../../api/client")
    vi.mocked(getFeedback).mockResolvedValue(
      baseDetail({
        status: "awaiting_review",
        pending_interrupt: { tool: "ask_customer_question", args: { question: "Which feature is broken?" } },
      }),
    )
    vi.mocked(reviewFeedback).mockResolvedValue(baseDetail({ status: "processing" }))

    renderAt("45")

    expect(await screen.findByText("Which feature is broken?")).toBeInTheDocument()
    const submitButton = screen.getByRole("button", { name: /submit answer/i })
    expect(submitButton).toBeDisabled()

    const user = userEvent.setup()
    await user.type(screen.getByPlaceholderText(/customer's answer/i), "The export button")
    await user.click(submitButton)

    await waitFor(() =>
      expect(reviewFeedback).toHaveBeenCalledWith(45, { type: "respond", message: "The export button" }),
    )
  })

  it("advances to the next HITL gate after a decision, even when the review response itself omits pending_interrupt", async () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    let responded = false
    vi.mocked(getFeedback).mockImplementation(async () =>
      responded
        ? baseDetail({ status: "awaiting_review", pending_interrupt: { tool: "generate_report", args: {} } })
        : baseDetail({
            status: "awaiting_review",
            pending_interrupt: { tool: "ask_customer_question", args: { question: "Which feature is broken?" } },
          }),
    )
    vi.mocked(reviewFeedback).mockImplementation(async () => {
      responded = true
      return baseDetail({ status: "awaiting_review", report: null })
    })

    renderAt("46")

    await screen.findByText("Which feature is broken?")
    const user = userEvent.setup()
    await user.type(screen.getByPlaceholderText(/customer's answer/i), "The export button")
    await user.click(screen.getByRole("button", { name: /submit answer/i }))

    expect(await screen.findByRole("button", { name: /approve report/i })).toBeInTheDocument()
    expect(screen.queryByText("Which feature is broken?")).not.toBeInTheDocument()
  })

  it("shows the report on a fresh page load if the submission was already completed earlier", async () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { getFeedback } = await import("../../api/client")
    vi.mocked(getFeedback).mockResolvedValue(
      baseDetail({
        status: "completed",
        report: {
          summary: "already handled",
          category: "praise",
          urgency: "low",
          customer_context: "x",
          policy_references: [],
          suggested_actions: [],
          confidence: 0.95,
          needs_human_review: false,
        },
      }),
    )

    renderAt("43")

    expect(await screen.findByText(/already handled/i)).toBeInTheDocument()
  })

  it("shows an error message when the submission cannot be loaded", async () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { getFeedback } = await import("../../api/client")
    vi.mocked(getFeedback).mockRejectedValue(new Error("not found"))

    renderAt("999")

    expect(await screen.findByText(/not found/i)).toBeInTheDocument()
  })

  it("shows an error message when submitting a review decision fails", async () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    vi.mocked(reviewFeedback).mockRejectedValue(new Error("review failed"))

    renderAt("42")

    await waitFor(() => expect(MockEventSource.instances).toHaveLength(1))
    MockEventSource.instances[0].emit("interrupt", JSON.stringify({ tool: "generate_report", args: {} }))

    const approveButton = await screen.findByRole("button", { name: /approve report/i })
    const user = userEvent.setup()
    await user.click(approveButton)

    expect(await screen.findByText(/review failed/i)).toBeInTheDocument()
  })

  it("renders a not-found state for a non-numeric id instead of opening a doomed stream", () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)

    renderAt("abc")

    expect(screen.getByText(/not found/i)).toBeInTheDocument()
    expect(MockEventSource.instances).toHaveLength(0)
  })
})
