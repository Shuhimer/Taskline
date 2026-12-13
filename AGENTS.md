# Development assignments

The Codex coordinator for this repository uses the appropriate role for each task. Models and reasoning levels follow `.codex/agents/*.toml`. A user's explicit model choice takes precedence.

| Role | Assignment |
| --- | --- |
| research | Code search, investigation, summaries, and existing frontend/backend tests |
| implementation | Features, fixes, and repetitive work with clear requirements and scope |
| planning | Product planning, UX decisions, cross-feature contracts, and sequencing |
| algorithms | Complex analysis, performance bottlenecks, and numerical correctness |
| expert | Core correctness, concurrency, or architecture issues that remain after Sol review, or exceptional complexity across multiple layers |

Start planning and complex implementation with Sol. When escalating to Astra, provide the problem, evidence, and completion criteria. Report if the required model is unavailable.

## Parallel work and context

- When two or more investigations, implementations, or checks are independent, the coordinator assigns them to sub-agents in parallel. Handle small changes directly. Do not use a separate model call for work that one local command can verify.
- Give each task its goal, paths and symbols to read, file scope, and completion criteria. Default to fresh context and share common search results as paths and summaries.
- Work sequentially when write targets overlap or results depend on earlier work. Sub-agents do not delegate again or change the shared checkout's branch. The coordinator handles integration and commits.
- Return results in 5–8 lines by default, covering changed locations, commands and results, and remaining issues. Quote only the log excerpts needed to explain failures.
- The coordinator verifies cross-task contracts and integrated results. Repeat checks when inputs change or integration warrants it. Exclude tokens, keys, and original user data from handoffs.

## Taskline workflow

- This configuration is a development Codex harness. The service's AI assistant configuration and API tools are managed in `backend/agent.py` and `.env.example`.
- The coordinator first defines the requested scope and completion criteria. Check UI behavior in `frontend/src`, API permissions and state transitions in the route modules under `backend/` (for example `task_routes.py`, `project_admin.py`), with shared helpers in `backend/app.py`, data integrity in `backend/schema.sql`, and user-visible behavior in `docs/user-guide.md`.
- For example, handle CSV copy changes directly or assign them to implementation. If parent task progress and dashboard numbers differ, algorithms traces the derivation rules. If a permission change affects both UI and API contracts, planning defines scope and validation scenarios.
- With dependencies installed, run `./scripts/check` from the repository root for backend and frontend tests and the production build. Follow the README and user guide for local setup.
- Verify actual behavior along changed paths. Check permissions with different roles and private projects, tree aggregation with parent, child, and closed states, and UI at the requested screen size along normal interaction paths. Run PostgreSQL or browser checks separately when needed; containers are optional.
- The default working branch is `master`. After reviewing changed files and validation results, the coordinator commits and pushes within the scope authorized in the session. Report unavailable models or checks that could not be run.
