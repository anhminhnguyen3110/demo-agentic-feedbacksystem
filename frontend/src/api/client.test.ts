import { afterEach, describe, expect, it, vi } from "vitest"
import { submitFeedback } from "./client"

describe("submitFeedback", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it("posts form data and returns the parsed response", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ id: 1, status: "processing" }),
    })
    vi.stubGlobal("fetch", fetchMock)

    const formData = new FormData()
    formData.append("text", "hello")
    const result = await submitFeedback(formData)

    expect(result).toEqual({ id: 1, status: "processing" })
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/feedback", { method: "POST", body: formData })
  })

  it("throws when the response is not ok", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: false, text: async () => "unsupported file type" }),
    )
    await expect(submitFeedback(new FormData())).rejects.toThrow("unsupported file type")
  })
})
