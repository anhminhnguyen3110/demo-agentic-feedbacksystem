import { act, renderHook } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { MockEventSource } from "../../testutils/MockEventSource"
import { useFeedbackStream } from "./useFeedbackStream"

describe("useFeedbackStream", () => {
  afterEach(() => {
    MockEventSource.instances = []
    vi.unstubAllGlobals()
  })

  it("transitions to awaiting_review on an interrupt event", () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { result } = renderHook(() => useFeedbackStream(1))

    expect(result.current.state).toBe("streaming")

    act(() => {
      MockEventSource.instances[0].emit("interrupt", "{}")
    })

    expect(result.current.state).toBe("awaiting_review")
  })

  it("parses which tool is pending from the interrupt event payload", () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { result } = renderHook(() => useFeedbackStream(8))

    act(() => {
      MockEventSource.instances[0].emit(
        "interrupt",
        JSON.stringify({ tool: "ask_customer_question", args: { question: "Which plan?" } }),
      )
    })

    expect(result.current.pendingInterrupt).toEqual({ tool: "ask_customer_question", args: { question: "Which plan?" } })
  })

  it("clears any stale pending interrupt when a fresh submission stream starts", () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { result, rerender } = renderHook(({ id }: { id: number | null }) => useFeedbackStream(id), {
      initialProps: { id: 9 },
    })

    act(() => {
      MockEventSource.instances[0].emit("interrupt", JSON.stringify({ tool: "generate_report", args: {} }))
    })
    expect(result.current.pendingInterrupt).not.toBeNull()

    rerender({ id: 10 })

    expect(result.current.pendingInterrupt).toBeNull()
  })

  it("transitions to completed on a done event without duplicating the report as a trace line", () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { result } = renderHook(() => useFeedbackStream(2))

    act(() => {
      MockEventSource.instances[0].emit("done", '{"summary": "ok"}')
    })

    expect(result.current.state).toBe("completed")
    expect(result.current.events).toEqual([])
  })

  it("records a structured step for an updates event", () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { result } = renderHook(() => useFeedbackStream(6))

    act(() => {
      MockEventSource.instances[0].emit("updates", '{"classify_feedback": {"category": "billing"}}')
    })

    expect(result.current.events).toEqual([{ kind: "step", text: '{"classify_feedback": {"category": "billing"}}' }])
  })

  it("coalesces streamed message tokens into a single growing trace entry", () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { result } = renderHook(() => useFeedbackStream(7))

    act(() => {
      MockEventSource.instances[0].emit("messages", '{"text": "I"}')
      MockEventSource.instances[0].emit("messages", '{"text": " will"}')
      MockEventSource.instances[0].emit("messages", '{"text": " start"}')
    })

    expect(result.current.events).toEqual([{ kind: "tokens", text: "I will start" }])
  })

  it("reflects failed/rejected statuses instead of collapsing them", () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { result } = renderHook(() => useFeedbackStream(5))

    act(() => {
      MockEventSource.instances[0].emit("status", '{"status": "failed"}')
    })

    expect(result.current.state).toBe("failed")
  })

  it("transitions to error on a malformed status payload", () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { result } = renderHook(() => useFeedbackStream(3))

    act(() => {
      MockEventSource.instances[0].emit("status", "not json")
    })

    expect(result.current.state).toBe("error")
  })

  it("transitions to error and records data on a server-sent error event", () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { result } = renderHook(() => useFeedbackStream(4))

    act(() => {
      MockEventSource.instances[0].emit("error", "LLM provider unavailable")
    })

    expect(result.current.state).toBe("error")
    expect(result.current.events).toEqual([{ kind: "error", text: "LLM provider unavailable" }])
  })

  it("does nothing when submissionId is null", () => {
    vi.stubGlobal("EventSource", MockEventSource as unknown as typeof EventSource)
    const { result } = renderHook(() => useFeedbackStream(null))
    expect(result.current.state).toBe("idle")
    expect(MockEventSource.instances).toHaveLength(0)
  })
})
