import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"
import Markdown from "./Markdown"

describe("Markdown", () => {
  it("renders headers, lists, and bold text as real elements", () => {
    render(<Markdown text={"# Title\n\n- one\n- two\n\n**bold**"} />)

    expect(screen.getByRole("heading", { name: "Title" })).toBeInTheDocument()
    expect(screen.getAllByRole("listitem")).toHaveLength(2)
    expect(screen.getByText("bold").tagName).toBe("STRONG")
  })

  it("renders a gfm table", () => {
    render(<Markdown text={"| A | B |\n|---|---|\n| 1 | 2 |"} />)

    expect(screen.getByRole("table")).toBeInTheDocument()
    expect(screen.getByText("1")).toBeInTheDocument()
  })

  it("strips cat -n style line-number prefixes so headers/tables parse correctly", () => {
    const readFileStyle = [
      " 1  # Title",
      " 2  ",
      " 3  ## Section",
      " 4  ",
      " 5  | A | B |",
      " 6  |---|---|",
      " 7  | 1 | 2 |",
    ].join("\n")

    render(<Markdown text={readFileStyle} />)

    expect(screen.getByRole("heading", { name: "Title" })).toBeInTheDocument()
    expect(screen.getByRole("heading", { name: "Section" })).toBeInTheDocument()
    expect(screen.getByRole("table")).toBeInTheDocument()
  })

  it("does not mistake a real markdown ordered list (digit-dot-space) for a line-numbered dump", () => {
    render(<Markdown text={"1. First step\n2. Second step\n3. Third step"} />)

    const items = screen.getAllByRole("listitem")
    expect(items).toHaveLength(3)
    expect(items[0]).toHaveTextContent("First step")
  })
})
