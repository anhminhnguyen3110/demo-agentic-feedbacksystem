import { render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"
import App from "./App"

vi.mock("./api/client", async () => {
  const actual = await vi.importActual<typeof import("./api/client")>("./api/client")
  return { ...actual, listFeedback: vi.fn().mockResolvedValue([]) }
})

describe("App", () => {
  it("renders the inbox at the root route", () => {
    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>,
    )
    expect(screen.getByRole("heading", { name: /inbox/i })).toBeInTheDocument()
  })

  it("renders the new feedback form at /new", () => {
    render(
      <MemoryRouter initialEntries={["/new"]}>
        <App />
      </MemoryRouter>,
    )
    expect(screen.getByRole("heading", { name: /new feedback/i })).toBeInTheDocument()
  })
})
