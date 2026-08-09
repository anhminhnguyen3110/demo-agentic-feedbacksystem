import ReactMarkdown, { Components } from "react-markdown"
import remarkGfm from "remark-gfm"

// Compact renderers so agent/tool output (file reads, model reasoning, reports) is
// legible inline instead of one flattened, unformatted wall of text.
const COMPONENTS: Components = {
  h1: ({ children }) => <h4 className="mt-2 mb-1 text-sm font-bold text-slate-800">{children}</h4>,
  h2: ({ children }) => <h4 className="mt-2 mb-1 text-sm font-bold text-slate-800">{children}</h4>,
  h3: ({ children }) => <h5 className="mt-2 mb-1 text-xs font-bold text-slate-700">{children}</h5>,
  p: ({ children }) => <p className="mb-1 last:mb-0">{children}</p>,
  ul: ({ children }) => <ul className="mb-1 list-disc space-y-0.5 pl-4">{children}</ul>,
  ol: ({ children }) => <ol className="mb-1 list-decimal space-y-0.5 pl-4">{children}</ol>,
  li: ({ children }) => <li>{children}</li>,
  strong: ({ children }) => <strong className="font-semibold text-slate-800">{children}</strong>,
  code: ({ children }) => <code className="rounded bg-slate-100 px-1 py-0.5 font-mono text-[0.85em]">{children}</code>,
  pre: ({ children }) => (
    <pre className="mb-1 overflow-x-auto rounded bg-slate-100 p-2 font-mono text-[0.85em]">{children}</pre>
  ),
  table: ({ children }) => (
    <div className="mb-1 overflow-x-auto">
      <table className="min-w-full border-collapse text-left text-xs">{children}</table>
    </div>
  ),
  thead: ({ children }) => <thead className="border-b border-slate-300 font-semibold">{children}</thead>,
  th: ({ children }) => <th className="border border-slate-200 px-2 py-1">{children}</th>,
  td: ({ children }) => <td className="border border-slate-200 px-2 py-1 align-top">{children}</td>,
  a: ({ children, href }) => (
    <a href={href} className="text-blue-600 underline" target="_blank" rel="noreferrer">
      {children}
    </a>
  ),
}

const LINE_NUMBER_PREFIX = /^\s*\d+\s{1,4}/

// Tool results that read a file (read_file on a skill/memory .md) come back "cat -n"
// style, one line number per line - which breaks every markdown block marker that
// must start at column 0 (#, -, |, ```). Strip the prefix so the underlying markdown
// renders instead of showing up as one flattened, unformatted line.
function stripLineNumbers(text: string): string {
  const lines = text.split("\n")
  const numbered = lines.filter((line) => LINE_NUMBER_PREFIX.test(line))
  if (numbered.length < 2 || numbered.length < lines.length * 0.5) return text
  return lines.map((line) => line.replace(LINE_NUMBER_PREFIX, "")).join("\n")
}

export default function Markdown({ text, className }: { text: string; className?: string }) {
  return (
    <div className={className}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={COMPONENTS}>
        {stripLineNumbers(text)}
      </ReactMarkdown>
    </div>
  )
}
