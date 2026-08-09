# CLAUDE.md

Project: Agentic Customer Feedback System. FastAPI backend + React frontend, containerized, LLM tracing via Langfuse.

```
backend/    FastAPI, vertical-slice structure, uv-managed
frontend/   React + TypeScript + Tailwind, Atomic Design
docker-compose.yml
```

## Principles

- SOLID, KISS, DRY, YAGNI, separation of concerns.
- Dependency injection everywhere a component needs a collaborator (`Depends` on backend, props/hooks on frontend). No module reaching for a global it was not handed.
- No comments in source. Names, types, and structure carry the meaning. Only exception: a one-line `# noqa` / `// eslint-disable` justification.
- No speculative abstractions: no interface with one implementation, no config for a value that never changes, no unused extension point.
- One primary export per file. The filename names that export.
- Fail fast and explicitly. No `except Exception: pass`, no `catch {}`.

## Size limits

| Unit | Refactor | Hard fail |
|---|---|---|
| Function / method | 40 lines | 60 |
| Class | 200 lines | 300 |
| React component body | 100 lines | 150 |
| File | 300 lines | 400 |
| Parameters | 4 | 5 (pass a model/object) |
| Nesting depth | 3 | 4 (guard clauses) |
| Cyclomatic complexity | 8 | 10 |

Over the limit means extract by concern, not by line count. Over the file limit means the module becomes a package with a re-export-only `__init__.py` / `index.ts`.

Inherited files under `src/infrastructure/**` and `src/modules/{user,tier,api_keys,rate_limit}` are grandfathered and excluded in lint config. Split them only when we substantially change one.

## Folder over flat file

A module becomes a folder as soon as it owns more than one concern.

- **Helpers never live in the file that uses them.** They go in the module's `helpers/`, one function per file, named for what they do. If two modules need the same helper it is not a helper: it moves to `src/modules/common/` (pure logic) or `src/infrastructure/` (I/O).
- **No new `utils` / `misc` / `common` dumping grounds.** Existing ones stay, no new ones.
- **Barrel files re-export, never implement.** `__init__.py` and `index.ts` hold imports and `__all__` / exports only.
- Depth beyond 4 levels under a layer root means flatten or split.

## Constants

- Zero magic numbers and strings in logic.
- Constants live in the owning module's `constants.py`, or a `constants/` package once past ~50 lines. Promote to `src/modules/common/constants.py` only when a second module needs them.
- Closed value sets are `Enum` / `StrEnum` in the module's `enums.py`, or `as const` unions in TS. Never loose strings.
- `UPPER_SNAKE_CASE`, typed (`Final`, `readonly`).
- A value that varies per environment is config, not a constant: it goes through `Settings` / `import.meta.env`.

## Backend

There is no `app/` package and no top-level `crud/`, `schemas/`, `services/` directories.

```
backend/src/
  infrastructure/   config, database, cache, rate_limit, auth, logging, security, taskiq
                    + llm/ (provider clients, Langfuse client, tracing decorator)
  interfaces/       main.py, api/v1/__init__.py (router registry), admin/
  modules/          user, tier, api_keys, rate_limit, common
                    + feedback/ (our domain slice)
                    + agents/ (graph/, tools/, prompts/ - one node/tool/prompt per file)
```

Domain slice shape: `__init__.py, models.py, schemas.py, crud.py, service.py, routes.py, dependencies.py, enums.py, constants.py, exceptions.py, helpers/`.

**Layering:** `interfaces -> modules -> infrastructure`, one direction, enforced by `import-linter`. `infrastructure` never imports upward. `modules` never import `interfaces` or FastAPI routing. Cross-module access is service to service, never crud to crud.

**Conventions:**

- `routes.py` is thin: validate, call the injected service, return a schema. Zero business logic or ORM queries. Register in `src/interfaces/api/v1/__init__.py`.
- `service.py` exposes a `<Domain>Service` class. Never imports FastAPI, never raises `HTTPException`; raises domain errors from `exceptions.py`, translated via `EXCEPTION_MAPPING` in `modules/common`.
- `crud.py` is a thin `FastCRUD(Model)` instance. Hand-written queries only where FastCRUD cannot express them, and still inside `crud.py`.
- `dependencies.py` provides the factory plus an `Annotated` alias (`FeedbackServiceDep`). Routes consume the alias, never construct services.
- ORM models never cross the API boundary. `AsyncSession` is injected, never module-level.
- Relative imports within a package, max two levels of `..`; deeper uses the root-absolute form.
- Async end to end; wrap unavoidable sync calls in `run_in_threadpool`.
- Config through `get_settings()`; new variables go in `Settings` and `.env.example` in the same commit.
- Logging through `infrastructure.logging.get_logger()`, correlation ID propagated into Langfuse traces. `print()` banned.
- Postgres + pgvector. Extension and vector columns via Alembic migration; `CREATE_TABLES_ON_STARTUP=false`.
- Langfuse v2 wraps every agent and tool call through one decorator in `infrastructure/llm/`, never hand-rolled spans in business logic.

**Tests** mirror `src/`, markers `unit` / `integration` / `e2e` / `slow`, no coverage % gate.

- Unit: pure logic, no I/O, LLM stubbed at the client seam.
- Integration: real Postgres via testcontainers. No mocked DB layer, no SQLite substitute.
- E2E: HTTP against a running app with a provisioned test DB.
- AAA, one behavior per test, no conditionals or loops in a test body, data from factories.

## Frontend

Shared domain-agnostic UI is atomic; domain-specific UI lives in feature slices and composes atoms.

```
frontend/src/
  components/    atoms/ molecules/ organisms/ templates/
  features/      <domain>/{api,components,hooks,helpers,constants,types.ts}
  pages/         route-level composition + data orchestration
  hooks/ lib/ constants/ types/
```

| Layer | May import | Fetching | Global state |
|---|---|---|---|
| atoms | nothing from `components/` | no | no |
| molecules | atoms | no | no |
| organisms | atoms, molecules | no | no |
| templates | all of the above | no | no |
| features/components | all of the above | via feature hooks | yes |
| pages | everything | yes | yes |

- Upward imports are a build failure. Organism level and below must render in a test from props alone.
- Every component is a folder: `index.ts` (re-export), `Button.tsx`, `Button.types.ts`, `Button.variants.ts`, `Button.test.tsx`.
- Components render; logic lives in `useX` hooks or `helpers/`. Server state via TanStack Query, local state via `useState`. Never mirror server data into local state.
- No `useEffect` for derived values: compute during render or memoize.
- Prop drilling deeper than 2 levels: composition first, context second. List keys are stable domain ids.
- Tailwind only. Tokens in `tailwind.config`, no arbitrary values, `cn()` (clsx + tailwind-merge) for composition, `cva` for variants, no nested ternaries in `className`.
- Absolute imports via `@/`. Zod validation at the network boundary, inferred types flowing inward and matching the backend schemas.
- Vitest + React Testing Library, queried by role and accessible name. E2E via chrome-devtools MCP against the dockerized stack.

## Naming

- Python: `snake_case` functions/modules, `PascalCase` classes, `UPPER_SNAKE_CASE` constants. `<Domain>Service`, `<Domain>ServiceDep`, `crud_<plural>`.
- TypeScript: `camelCase` values, `PascalCase` components/types, `useX` hooks, `handleX` handlers, `onX` props.
- Booleans read as predicates (`is_`, `has_`, `should_`). Functions are verb phrases, files are nouns.
- No standalone `data`, `info`, `manager`, `handler`, `helper`.

## Infra

- `docker-compose.yml` brings up `db`, `backend`, `frontend`. Keep the service name `db`.
- Postgres image must include pgvector (`pgvector/pgvector:pg16`), not plain `postgres`.
- Backend Dockerfile targets: `dev` locally, `prod` for deploys, `migrate` as a one-shot `alembic upgrade head` job before backend starts.
- Non-root runtime user, pinned images, healthchecks, `depends_on: condition: service_healthy`.
- `uv` for dependencies, `uv.lock` committed, commands as `uv run`. Local and CI both go through docker-compose.

## Secrets

- Never hardcode API keys (LLM provider, Langfuse, DB credentials).
- All secrets read through `Settings` from `.env` (gitignored). `.env.example` lists every variable with a placeholder, never a real value.
- Secrets never appear in logs, error responses, or Langfuse trace metadata.

## Enforcement

Backend: ruff (extend the shipped `E,F,I,UP` with `B,SIM,TRY,ANN,ERA,C901,PLR0912,PLR0913,PLR0915,TID252`; `max-complexity 10`, `max-args 5`), pyrefly in CI, vulture for dead code, import-linter for the layering contracts, detect-secrets in pre-commit. Per-file ignores for the grandfathered paths.

Frontend: eslint + prettier, `eslint-plugin-boundaries` for the atomic import matrix, typescript-eslint strict (`no-explicit-any`, `no-non-null-assertion`, `exhaustive-deps` as errors), `max-lines`/`max-lines-per-function`/`complexity`/`max-depth`/`max-params` set to the numbers above, dependency-cruiser for cycles, knip for unused files and exports.

Both: extend the existing `linting` / `type-checking` / `tests` workflows rather than adding parallel ones. CI blocks merge on lint, types, tests, structural contracts. Conventional Commits, one concern per PR.

## Reference

Original assessment spec: `Technical Assessment.pdf` / `Test Assessment Instructions.docx` in this folder.
