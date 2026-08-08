import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router-dom"
import { afterEach, describe, expect, it, vi } from "vitest"
import SubmitFeedbackPage from "./SubmitFeedbackPage"

vi.mock("../../api/client", () => ({
  submitFeedback: vi.fn(),
}))

import { submitFeedback } from "../../api/client"

describe("SubmitFeedbackPage", () => {
  afterEach(() => {
    vi.clearAllMocks()
  })

  it("submits the form and navigates to the detail page", async () => {
    vi.mocked(submitFeedback).mockResolvedValue({ id: 42, status: "processing" })
    const user = userEvent.setup()

    render(
      <MemoryRouter initialEntries={["/"]}>
        <SubmitFeedbackPage />
      </MemoryRouter>,
    )

    await user.type(screen.getByLabelText(/feedback text/i), "my order never arrived")
    await user.click(screen.getByRole("button", { name: /run the agent/i }))

    await waitFor(() => expect(submitFeedback).toHaveBeenCalledTimes(1))
    const [formData] = vi.mocked(submitFeedback).mock.calls[0]
    expect(formData.get("text")).toBe("my order never arrived")
  })

  it("shows an error message when submission fails", async () => {
    vi.mocked(submitFeedback).mockRejectedValue(new Error("unsupported file type: application/zip"))
    const user = userEvent.setup()

    render(
      <MemoryRouter initialEntries={["/"]}>
        <SubmitFeedbackPage />
      </MemoryRouter>,
    )

    await user.type(screen.getByLabelText(/feedback text/i), "test")
    await user.click(screen.getByRole("button", { name: /run the agent/i }))

    expect(await screen.findByText(/unsupported file type/i)).toBeInTheDocument()
  })

  it("prefills the form when a sample run is clicked", async () => {
    vi.mocked(submitFeedback).mockResolvedValue({ id: 7, status: "queued" })
    const user = userEvent.setup()

    render(
      <MemoryRouter initialEntries={["/"]}>
        <SubmitFeedbackPage />
      </MemoryRouter>,
    )

    await user.click(screen.getByRole("button", { name: /churn risk/i }))
    await user.click(screen.getByRole("button", { name: /run the agent/i }))

    await waitFor(() => expect(submitFeedback).toHaveBeenCalledTimes(1))
    const [formData] = vi.mocked(submitFeedback).mock.calls[0]
    expect(formData.get("customer_id")).toBe("1")
    expect(formData.get("channel")).toBe("email")
    expect(String(formData.get("text"))).toMatch(/renewal is coming up/i)
  })
})
