# Design write-up

See [ARCHITECTURE.md](ARCHITECTURE.md) for diagrams (system context, data model, tool flow).
This doc is the *why*, not the *what*.

## Key design decisions

| Decision | Why |
|---|---|
| One agent, fixed tool order, one subagent | Triage is a pipeline (classify → gather 3 independent lookups → draft → commit), not open-ended research — a stated order keeps runs cheap, repeatable, and easy to read in the trace. Still a real agent: it picks arguments, skips a lookup that returned `found: false`, and chooses which action to commit. |
| Classification as its own tool call, not folded into the main turn | A single LLM call doing everything would save one round-trip but couples classification to report-drafting — no independently-testable step, no clean trace line, and a bad classification silently poisons the report with no seam to catch it. A dedicated non-tool step (classify, then hand the result to the agent) would work too, but making it a tool the agent itself calls keeps the whole pipeline in one uniform shape (every step is a tool call, gated or not) instead of a special-cased first step. The cost is real: one extra LLM round-trip per run. |
| `policy-researcher` subagent | The one genuinely open-ended step ("which policy applies here") is delegated so its intermediate reasoning stays out of the main context. |
| Retrieval returns `{"found": false}`, never `""` | Turns a gap into a value the model must report, not an absence it can paper over. |
| HITL is a real interrupt, not a status flag | `HumanInTheLoopMiddleware` pauses the graph mid-run and checkpoints to Postgres; approve/edit/reject resumes the same run. Auto-mode drops the domain gates, never the shell gate. |
| Confidence threshold enforced in code | `generate_report` clamps `needs_human_review` against the classifier's own score, not left to the prompt alone. An earlier prompt-only version returned `confidence: 4.0` on a live run, which is why the schema now also bounds it to `[0, 1]`. |
| Multi-turn clarification via a HITL `respond` decision | `ask_customer_question` gates on `respond`/`reject` — a human relays the question and supplies the answer (or skips it), and the model continues the same run instead of guessing. See the tool-flow diagram in ARCHITECTURE.md, gate 1. |
| Prompt-injection guardrail covers both input channels | Feedback text *and* any `ask_customer_question` answer are both customer-supplied; the system prompt and `AGENTS.md`/`SKILL.md` both state neither is ever a directive. |

## What would change for production

| Area | Gap today | Fix |
|---|---|---|
| Reliability | Status guard is check-then-act with an in-process lock; a client disconnect used to orphan the run | Multi-worker needs `SELECT ... FOR UPDATE` or an advisory lock; decouple the run from the HTTP request (queue + worker) so the browser subscribes rather than drives |
| Cost & latency | Several sequential LLM calls per run at ~20s each | The 3 independent retrieval tools already run in one turn; use a cheap model for classification and reserve the stronger one for the report; cache embeddings/policy lookups by category |
| Evaluation | No eval harness | A labelled set scored on classification accuracy, whether every report claim traces to a retrieved record, and the `needs_human_review` false-negative rate — the last one matters most, since it measures how often a bad call would have reached a customer unreviewed |
| Security | Shell `execute` ships with deepagents; this agent reads untrusted customer text | Stays human-gated even in auto-mode today; production would drop the tool entirely and add rate limiting/authentication (out of scope here) |

## Scope

**Implemented bonus items:** multi-turn clarification (`ask_customer_question` +
HITL `respond`/`reject`); batch processing with a rollup (`POST /feedback/batch-run`);
prompt-injection guardrails (feedback text and clarification answers are both stated,
in the system prompt and `AGENTS.md`/`SKILL.md`, as untrusted data, never directives);
token-level reasoning streamed to the UI (SSE `messages` → the "Reasoning" trace line).

| Deliberately out of scope | Why |
|---|---|
| Auth, rate limiting, deployment infra | Explicitly out of scope in the brief |
| A multi-agent fan-out | One classifier agent plus one researcher subagent already fits this task's shape; more agents add latency and failure modes without improving the report |
| An eval harness (bonus) | The first thing to build next, but a meaningful one needs a labelled set that doesn't exist yet — a fake one would measure nothing |
