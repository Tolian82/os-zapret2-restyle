# AGENTS.md

This is the mandatory repository bootstrap. It is a map to current authority, not an additional rule book.

## Mandatory cold start

For a new session or after a long break, read completely through EOF in this order:

1. `AGENTS.md`;
2. `docs/START_HERE.md` — exact current `_N` handoff and immediate task;
3. `docs/PROJECT_STATE.md` — current facts for the active version line;
4. `docs/DOCUMENTATION_RULES.md` — documentation rules (`DOC-*`);
5. `docs/PROJECT_PRINCIPLES.md` — project-development rules (`DEV-*`);
6. `docs/DEVELOPMENT_PLANNING.md` — specification, plan and functional-block execution;
7. `docs/TESTING_RULES.md` — R0–R3, evidence and CI test selection;
8. `docs/CHAT_RULES.md` — owner/assistant chat rules (`CHAT-*`);
9. `docs/GITHUB_PUBLICATION.md` — GitHub delivery and queue/trigger rules (`GH-*`);
10. `docs/ROADMAP.md` — complete concise master plan;
11. `docs/INDEX.md` — navigation/integrity map;
12. only specialist documents selected by the current handoff.

This order is context-first: learn the exact current task and facts before loading the complete rule canon, while still reading every canonical rule book before project mutation (`DOC-016`).

If a mandatory document is truncated or paginated, continue to EOF. If required authority cannot be read safely, do not guess (`GH-003`).

## Six canonical rule books

- documentation structure, maintenance, reading, archiving, and reference integrity: `DOC-*`;
- fundamental project design, engineering, version and product principles: `DEV-*`;
- development planning and functional blocks: `docs/DEVELOPMENT_PLANNING.md`;
- testing, risk R0–R3 and qualification: `docs/TESTING_RULES.md`;
- meaning of owner instructions and owner-facing communication: `CHAT-*`;
- repository, branch, PR, CI, merge, package, release, and GitHub hygiene: `GH-*`.

GitHub queue/trigger and test-budget rules are `GH-066`–`GH-072` in `docs/GITHUB_PUBLICATION.md` and `docs/TESTING_RULES.md`: pre-push fast verification, scoped S0–S3 checks, qualified native/KVM test hosts, fail-fast infrastructure gates, bounded VM time, safe PR supersession and hourly watchdog. In particular, `GH-071` governs native-runner readiness and real installed evidence, while `GH-072` requires fast red→green user-path checks before unrelated matrices. For every active interaction, follow the binding [mandatory parallel execution rule](docs/TESTING_RULES.md#mandatory-parallel-execution) (owner reaffirmed 2026-12-07); no unjustified sequential CI or idle qualified resources while independent necessary work is ready. The linked operational dispatch gate is an execution precondition: before the next independent production edit, dispatch all ready necessary checks, record concrete blockers and act on their unblocking path; run independent portable checks in a bounded parallel batch. The linked cold-start/end-of-cycle routing closure covers the entire approved functional block: reconcile actual candidate, protected TNAS admission, queue and independent required work before new implementation and before returning. Use the existing active issue for the compact workset and do not leave actionable READY checks undispatched. This is an authority pointer, not an additional rule book.

Each current general rule has one normative home. Each book contains an explicit inbound/outbound cross-reference registry; CI verifies that the registries and real rule references agree (`DOC-042`–`DOC-045`).

## Current-work documentation flow

Current development state follows one flow under `DOC-024`: `START_HERE.md -> PROJECT_STATE.md -> version-line archive`.

- active work, the immediate boundary, and the exact next action live in `START_HERE.md`;
- durable facts established by completed work flow into `PROJECT_STATE.md` for the active second-component line;
- when that line closes, its final state flows into the version-line archive;
- current ledgers, decisions, devlogs, and evidence preserve chronology, rationale, and proof but do not become parallel owners of current state.

The six rule books are reserved for durable canon and hard rules. Ordinary current work does not become a new canonical rule merely because it is important now.

## Reading efficiently without losing freshness

Level-1 reading is repository-state scoped (`DOC-049`). During one continuous piece of work, already-read mandatory files need not be reloaded when the exact repository state has not changed. If `main` advances, compare the new state and reread every affected mandatory/current document before further mutation.

Level 2 contains current-line/current-task detail. Level 3 contains historical rationale and proof. Load those only when `START_HERE.md`, `INDEX.md`, or the current problem requires them.

## Implementation-to-documentation checkpoint

This is an execution reminder for **existing** canonical rules, not another rule book.

Before announcing or starting implementation, compare the claimed missing behavior with its real production entrypoint/call path, current tests and applicable CI. Record the proof level separately: **implemented in source**, **verified in CI/package**, or **confirmed owner-live**. An already implemented feature may be reopened only for a demonstrated defect, changed requirement or new evidence (`DEV-004`–`DEV-005`, `DEV-011`–`DEV-013`).

For each completed functional block, apply `DEV-007`, `DEV-017`, `DEV-061`, `DEV-062` and `DEV-072`: name the observable user scenario, its pre-fix failing end-to-end reproducer and acceptance evidence before code, and resolve a blocking defect before moving to another increment. Report changed / actually verified / still unconfirmed under `CHAT-003`; do not convert CI counts into installed-page acceptance. Architecture changes still require the evidence and authority in `DEV-018`–`DEV-019`.

After every completed logical functional block, reconcile affected facts under `DOC-036`–`DOC-037` and `DOC-047`: replace superseded assertions in `PROJECT_STATE.md`, preserve exactly one next action in `START_HERE.md`, update `ROADMAP.md` only when milestone priorities change, and put per-revision chronology only in the current-line ledger. Do not update documents that have no changed facts, and never append revision diaries to handoff, state, roadmap or TЗ. For every newly completed milestone cite the real entrypoint and verification evidence; a failed/skipped CI job, mock and live experiment have distinct proof status.

Validate `VERSION`/`PLUGIN_REVISION` against handoff/state/release metadata, not ROADMAP formatting or a moving `_N` suffix in its heading.

## Continue the project

After the mandatory set, follow `START_HERE.md`. It contains the exact current boundary, recently established result, next task, required specialist reading, and acceptance criteria. The owner's newest unambiguous instruction remains binding under `DEV-001` and `CHAT-026`.
