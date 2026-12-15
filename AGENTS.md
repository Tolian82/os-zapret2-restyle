# AGENTS.md

This is the mandatory repository bootstrap. It is a map to current authority, not an additional rule book.

## Execution priorities — owner approved 12 December 2026

1. Deliver the observable functional result, not a count of internal operations (`DEV-007`, `DEV-062`, `CHAT-003`).
2. One functional block, one current integration branch, one PR into `main`; advance the same PR at coherent Source-qualified checkpoints (`GH-010`, `GH-064`).
3. Finish the current dependent work before adding new prerequisites; keep related edits local until a coherent candidate is ready (`DEV-007`, `GH-066`).
4. Dispatch independent necessary checks in parallel on qualified resources; minimize scope, not concurrency (`DEV-061`, `GH-069`–`GH-072`).
5. Resolve blockers actively, maintain exact proof levels, and prefer the simplest safe implementation. Never weaken FD9, Config, WAL, IPFW, recovery or required Native gates (`DEV-048`).
6. Keep repository hygiene and current handoff accurate; a temporary Source ref is not a development line (`GH-028`–`GH-030`, `DOC-024`).
7. Deliver the qualified result into `main` and verify it; Source PASS alone never authorizes merge (`GH-024`–`GH-026`).

### End-of-cycle execution gate

Before returning, reconcile the existing Issue/PR workset (no separate registry):

- exact `main`, active PR/head, latest candidate and unique history preserved; if the PR is behind, state the concrete blocker and next action;
- temporary Source refs within the normal two-ref budget, or an exact preservation/active-job/permission exception and attempted cleanup;
- all independent necessary READY checks dispatched with real run IDs, or concrete admission blockers and unblocking attempts;
- changed durable facts and one next action reconciled in the current handoff/state; transient check progress stays in the Issue;
- the next action closes the approved functional block; do not report a private helper or test count as installed acceptance.

This is the execution checkpoint for the linked existing canonical rules, not an additional rule book. A real blocker keeps the corresponding operation OPEN, not silently PASS. No mandatory safety gate is waived.

## Mandatory scoped cold start

**Owner-approved process optimisation 11 December 2026.** A new chat still starts from authoritative repository state, not memory. Mandatory minimal read **before a routine edit**:

1. Resolve exact canonical repo, main SHA and active task branch/head; verify current identity, VERSION and PLUGIN_REVISION from source.
2. Read this AGENTS, current [START_HERE](docs/START_HERE.md), [PROJECT_STATE](docs/PROJECT_STATE.md), relevant rule sections in the six canonical books, and [INDEX](docs/INDEX.md). Select the actual current task/Issue and the relevant specialist contract, original source paths and evidence. Do not automatically load all six books, ROADMAP and full history for a small change. Before reconstructing or editing an unfinished candidate, consult the owner-approved [private checkpoint repository](https://github.com/Tolian82/os-zapret2-restyle-checkpoints) and the recovery instructions in START_HERE; compare its latest verified manifest with the active Issue and exact upstream identity. It is backup storage, never a second integration line.
3. For a GitHub change apply current GH-004/GH-006/GH-007, compare same-scope PRs, and check the exact base/head. For release/package/merge, the full version/release/admission contract remains mandatory.
4. Escalate document reading by **actual risk**: product runtime/FD9/IPFW/WAL, architecture, migration, Native VM, credentials or packaging require the complete affected DEV/TEST/GH/domain rules and all necessary specialist documents through EOF; conflicting or unknown boundaries require reading full corresponding canonical books. Source-only documentation or tooling edits can use scoped reading and R0 risk-based tests. On missing authority, stop only dependent mutation, do not guess.

**Chromium / Playwright CI:** before preparing, launching or diagnosing any browser gate, read the [mandatory Chromium operational route](docs/GITHUB_PUBLICATION.md#chromium-ci-operational-route) and its linked test/evidence contracts. Reuse the qualified route and its existing fast preflight before requesting an OPNsense VM.

Existing decisions and immutable release identities remain binding. Do not infer access, an installed package, LIVE or CLEAN from a CI fixture. Refer to DOC-016/GH-006.

## Six canonical rule books

Canonical file index (load the required sections by task/risk, all of the affected book for safety/release): [DOC](docs/DOCUMENTATION_RULES.md), [DEV](docs/PROJECT_PRINCIPLES.md), [PLANNING](docs/DEVELOPMENT_PLANNING.md), [TESTING](docs/TESTING_RULES.md), [CHAT](docs/CHAT_RULES.md), [GH](docs/GITHUB_PUBLICATION.md). These files keep their original rule IDs and authority; navigation is not an instruction to read all six on every routine change.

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

Reading is task/risk and repository-state scoped (DOC-016, DOC-049). Within one continuous work session, compare changed paths and reload only affected authority and dependencies when main advances; never mechanically reread unchanged books. For a changed risk boundary, expand the profile before acting.

Level 2 contains current-line/current-task detail. Level 3 contains historical rationale and proof. Load those only when `START_HERE.md`, `INDEX.md`, or the current problem requires them.

## Implementation-to-documentation checkpoint

This is an execution reminder for **existing** canonical rules, not another rule book.

Before announcing or starting implementation, compare the claimed missing behavior with its real production entrypoint/call path, current tests and applicable CI. Record the proof level separately: **implemented in source**, **verified in CI/package**, or **confirmed owner-live**. An already implemented feature may be reopened only for a demonstrated defect, changed requirement or new evidence (`DEV-004`–`DEV-005`, `DEV-011`–`DEV-013`).

For each completed functional block, apply `DEV-007`, `DEV-017`, `DEV-061`, `DEV-062` and `DEV-072`: name the observable user scenario, its pre-fix failing end-to-end reproducer and acceptance evidence before code, and resolve a blocking defect before moving to another increment. Report changed / actually verified / still unconfirmed under `CHAT-003`; do not convert CI counts into installed-page acceptance. Architecture changes still require the evidence and authority in `DEV-018`–`DEV-019`.

After every completed logical functional block, reconcile affected facts under `DOC-036`–`DOC-037` and `DOC-047`: replace superseded assertions in `PROJECT_STATE.md`, preserve exactly one next action in `START_HERE.md`, update `ROADMAP.md` only when milestone priorities change, and put per-revision chronology only in the current-line ledger. Do not update documents that have no changed facts, and never append revision diaries to handoff, state, roadmap or TЗ. For every newly completed milestone cite the real entrypoint and verification evidence; a failed/skipped CI job, mock and live experiment have distinct proof status.

Validate `VERSION`/`PLUGIN_REVISION` against handoff/state/release metadata, not ROADMAP formatting or a moving `_N` suffix in its heading.

## Continue the project

After the scoped cold start, follow `START_HERE.md`. It contains the exact current boundary, recently established result, next task, required specialist reading, and acceptance criteria. The owner's newest unambiguous instruction remains binding under `DEV-001` and `CHAT-026`.
