# Design write-up

## Why the agent is structured this way

**One agent, a fixed tool order, one subagent.** The triage task has a known shape:
classify, then gather three independent pieces of context, then draft a report, then
commit an action. That is a pipeline, not an open-ended research problem, so the
system prompt states the order explicitly rather than letting a ReAct loop rediscover
it each run. It keeps runs cheap and repeatable, and it makes a wrong run easy to read:
the trace shows which step produced the bad value.

It is still a real agent, not a chain — the model chooses arguments, can skip a lookup
that returned `found=false`, and decides which action to commit. The one place open-ended
reasoning genuinely helps is "which policy applies here", so that is delegated to a
`policy-researcher` subagent whose intermediate reasoning stays out of the main context.

**Grounding is enforced by shape, not by asking nicely.** Retrieval tools return
`{"found": false}` rather than an empty string, so a gap is a value the model has to
report rather than an absence it can paper over. The prompt tells it to state gaps; the
tool contract makes doing otherwise visible in the trace.

**Human-in-the-loop is a real interrupt, not a status flag.** `generate_report` and
`record_action` are gated by `HumanInTheLoopMiddleware`. The graph pauses mid-run,
state is checkpointed to Postgres, and the officer's approve/edit/reject resumes the
same run. Nothing reaches the system of record before that. Auto-mode drops those
two gates for unattended batch triage — but not the shell gate (below).

**The confidence rule lives in code.** "Confidence below 0.6 forces review" is enforced
in `generate_report` against the classifier's own score, not left to the model. An earlier
version only stated it in the prompt; a live run returned `confidence: 4.0`, which is why
the schema now bounds it to `[0, 1]`.

## What would change for production

- **Reliability.** The status guard is check-then-act with an in-process lock; a
  multi-worker deployment needs `SELECT ... FOR UPDATE` or an advisory lock. A client
  disconnect mid-run currently orphans the run — real deployments should decouple the
  agent run from the HTTP request (queue + worker) and let the browser subscribe to
  progress rather than drive it.
- **Cost and latency.** Each run is several sequential LLM calls at ~20s each. The three
  retrieval tools are independent and should be issued in one turn; classification is a
  cheap-model job while the report needs the stronger one. Cache embeddings and policy
  lookups by category.
- **Evaluation.** There is no eval harness. The right one is a labelled set scored on
  classification accuracy, whether every report claim traces to a retrieved record, and
  the false-negative rate on `needs_human_review` — that last one is the number that
  matters, because it measures how often a bad call reached a customer unreviewed.
- **Security.** deepagents ships a shell `execute` tool and this agent reads untrusted
  customer text, so `execute` stays human-gated even in auto-mode and writes are confined
  to `/memories/`. Production would drop the tool entirely and add rate limiting and
  authentication, which are out of scope here.

## What was deliberately left out

- **Auth, rate limiting, deployment infra** — explicitly out of scope in the brief.
- **A multi-agent fan-out.** One classifier agent plus one researcher subagent is enough
  for this task; more agents would add latency and failure modes without improving the
  report.
- **An eval harness** (bonus). Named above as the first thing to build next, but a
  meaningful one needs a labelled set that does not exist yet, and a fake one would
  measure nothing.
- **Multi-turn clarification** (bonus). The ambiguous-input path instead produces a
  low-confidence report flagged for human review, which is the same outcome one step
  earlier and does not require holding a conversation open.
- **Streaming the agent's token-level reasoning to the UI.** The trace shows tool steps;
  full reasoning goes to Langfuse rather than the officer's screen.
