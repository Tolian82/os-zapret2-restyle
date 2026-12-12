# Development planning and functional-block execution

**Status:** CANONICAL · MANDATORY LEVEL 1
**Updated:** 2026-12-06

The normative home for general specification preparation, development planning, functional-block execution and progress. Existing DEV identifiers are preserved. See [PROJECT_PRINCIPLES.md](PROJECT_PRINCIPLES.md) for product architecture and safety, [TESTING_RULES.md](TESTING_RULES.md) for verification, [GITHUB_PUBLICATION.md](GITHUB_PUBLICATION.md) for delivery, [DOCUMENTATION_RULES.md](DOCUMENTATION_RULES.md) for documentation and [CHAT_RULES.md](CHAT_RULES.md) for owner communication.

## Functional outcomes and approved scope

DEV-007. **Correctness and an observable result define each logical increment.** Before implementation, name the user scenario, bounded change and evidence required to accept it. Prefer the smallest change that fully solves the confirmed problem and preserves required behavior. A discovered blocking defect remains the current task until corrected and checked; do not advance to an unrelated increment or declare the blocked scenario complete. If the required environment is unavailable, record the concrete boundary and leave acceptance open. Commit count, test count and internal component completion are not substitutes for the user-visible result. Resolve the blocking defect before advancing its dependent work; do not suspend independent necessary checks on eligible resources merely because the current block has an open result. Limit dependent work in progress to the current observable functional block. Assemble its linked prerequisites locally where possible, then exercise the shortest complete production entrypoint before opening another dependent internal mechanism. A private helper counts only as a prerequisite; close the user scenario or record a specific blocked boundary. Independent necessary work and acceptance checks remain parallel.

**Functional-block principle (owner-approved 2026-11-26):** Plan backwards from an observable accepted result. All logically linked code, configuration, UI, test and documentation edits needed for that result form one functional block by default. Define before implementation: specification/requirement and outcome; linked changes and exact production paths/dependencies; explicit exclusions and boundaries; highest risk R0–R3 under DEV-072; existing tests and independently justified additions; objective acceptance and stop criteria; one logical PR and necessary CI under GH-010. The specification defines what and the ordered plan defines when. Private helpers and internal checkpoints are not independently deliverable results. Never combine unrelated work or cross a mandatory GO/compatibility/safety boundary.

DEV-017. **One logical engineering scope remains one logical change.** Same-root-cause repairs, tests, and documentation belong together; unrelated improvements wait for their own scope. GitHub same-scope handling is enforced by `GH-011`.

Use the observable user operation as the unit for selecting CI. During implementation, run the shortest check that exercises the changed path. Run the planned acceptance set when the block is assembled. Keep the approved PR boundary and its exact-head checks, including when several blocks share a final PR. Run a full native scenario earlier when it answers a concrete question about safety or acceptance. DEV-061 and DEV-072 govern the evidence required for the affected path.

Keep linked fixes in the same block. Split it only for an independent outcome, a mandatory dependency or compatibility gate, a demonstrated safety or review need, or a concrete technical blocker. Record the reason. At completion reconcile affected documents under DOC-036 and DOC-037.

DEV-019. **Requirements or architecture changes require explicit rationale.** A change to approved user-visible behavior, safety semantics, ownership, or public contract is not smuggled in as an implementation cleanup.

Prepare a specification with purpose, observable behavior, constraints, interfaces, safety/non-goals, acceptance criteria and explicit owner decisions. Prepare the ordered implementation plan with the functional-block template in DEV-007, dependency order and existing evidence. Link general rules instead of copying them; do not quietly turn speculative details or unrelated tests into new requirements. Preserve approved requirements, GO boundaries and owner authorization.

DEV-047. **Progress is measured by accepted functionality.** A user-facing feature is complete only after its approved acceptance criteria are evidenced at the required source, CI/package, and installed-appliance levels. Commit counts, revision increments, test volume, and speculative hardening do not substitute for end-to-end acceptance. Once a usable implementation exists, prioritize its qualified delivery and owner-observed verification over unrelated internal expansion.

Measure progress by accepted functional blocks and outstanding acceptance criteria, not by internal implementation steps or test counts.

**Owner decision 2026-12-02, strengthened 2026-12-06 — mandatory planning for parallel completion.** Apply [mandatory parallel execution](TESTING_RULES.md#mandatory-parallel-execution) in every active interaction, before candidate publication and after material results or capacity changes. Maintain the smallest working set of necessary checks in the approved functional scope: exact candidate, actual prerequisite/result or shared-resource dependency, eligible runner, availability, launch route, expected evidence and observed state. Prepare the launch route together with the test. Dispatch **all independent ready checks concurrently** on available qualified resources in the same active cycle, not one per conversation or one per functional block. Sequential execution is permitted only for an actual dependency (including shared exclusive state); unavailable/occupied/unqualified capacity, real authorization/budget limits and safety interlocks are explicit blockers, not excuses to serialize other work. An outstanding verdict, TNAS preference, minimal-test policy, one logical commit or ordered acceptance plan is not a dependency between unrelated checks. While tests run, prepare or implement independent authorized work on an isolated candidate without crossing real GO boundaries, changing the immutable tested inputs or expanding scope. Reconcile before integration. No duplicate or manufactured tests, extra stages or commits to keep an executor busy.

For actual efficiency reviews distinguish implementation time, preparation of necessary tests, runner execution time (including parallel runner-hours), calendar critical-path time, queue/wait/cleanup time, avoidable idle time with ready eligible work, product defects, fixture defects, dispatch/runner failures and unclassified failures. Use actual timestamps and verdicts, do not infer guest execution duration from observer elapsed time or claim a missing run as a test. Count each failure class separately; label unavailable measurements unknown. Record meaningful deviations and their corrective actions with the existing functional-block evidence, not a new daily reporting bureaucracy. Optimize calendar time to accepted functionality, never at the expense of required checks or safety.

**Owner decision 2026-11-30 — product over testing.** The goal is a finished, reliable and convenient Zapret2 plugin, not the world's most elaborate plugin testing system (owner: «Наша цель — законченный, надёжный и удобный плагин Zapret2, а не создание самой совершенной в мире системы тестирования плагина Zapret2»). Deliver the largest coherent functional block allowed by the approved plan and safety boundaries. No new micro-stages, test-only checkpoints, intermediate handoff documents or CI cycles merely to show progress. Reuse existing architecture and evidence; fix linked implementation defects together. A completed block, not a private helper, is the reporting and acceptance unit. Reconcile documentation once at the functional boundary; intermediate records only for a material blocker or safety decision. Do not reduce the approved specification, change stage order or weaken critical safeguards.

**Owner decision 2026-11-30 — planning in interaction cycles.** One cycle is the entire interval from a user message authorizing or continuing work until the assistant ends its response and needs another user message to resume. A cycle is NOT a commit, test run, CI job, technical stage, elapsed time or new chat; multiple operations can and should fit in one cycle when safe. Report remaining work in estimated cycles as well as functional blocks, and minimize avoidable user interventions. While the tools allow it, monitor required CI to a verdict, repair a linked failure and continue the approved block within the same interaction. If progress needs an owner decision, an unavailable resource or more execution time than the tools permit, report the specific blocker and the next action. Never promise background work or weaken acceptance. Estimates are approximate, count future cycles excluding the current planning response, and are revised when actual evidence changes scope; distinguish forecast from guarantee. Initial forecast at c800b0a8 (retention source and both existing reboot regressions SUCCESS): remaining Lab 2 optimistic / 4 realistic cycles, unified callers 3 / 5, decision engine and Reload 3 / 5; total to S14 8 / 14, risk scenario 18–22. S14 acceptance 4 / 7 additional; total through S14 12 / 21. These numbers are the assistant's planning estimate, not owner-approved acceptance limits.

DEV-049. **Model initiative improves the approved plan, but does not silently extend it.** The model shall identify and propose demonstrably useful changes to decisions, requirements, design, or priorities, explaining evidence, expected benefit, cost, and risk. New, unapproved research directions are outside the mandatory current delivery scope; an initiative becomes a required workstream only after owner agreement. The model continues to execute already approved work without unnecessary reapproval.

DEV-063. **The approved specification, ordered plan, and canonical rules govern delivery; do not create side projects from technical difficulties.** The owner's current approved specification defines **what** to deliver, the approved plan defines **the sequence**, and the canonical rules govern **how** to implement and verify it. Work toward the observable accepted result using the existing architecture and the smallest necessary same-scope correction; a discovered obstacle is not permission to start a separate subsystem, speculative safety mechanism, open-ended test campaign, documentation project, or competing implementation. Propose an actually necessary change of scope or approach with its evidence and impact, but do not implement it as an assumed prerequisite. **If a decision, approach, or choice remains uncertain after checking the approved authority and evidence, ask the owner before acting on that uncertainty under `CHAT-014`; never silently guess or substitute a plausible personal preference.** Do not ask again for settled decisions or ordinary already-authorized steps.

Preserve actual dependency order and GO boundaries, not arbitrary serial ordering of independent checks; apply [mandatory parallel execution](TESTING_RULES.md#mandatory-parallel-execution) within each stage and across independent authorized work; group linked edits within each stage. Replan only when direct evidence changes the block's scope; record the reason rather than recursively inventing micro-stages. Do not expand testing after the chosen gates pass except under DEV-061 and DEV-072.

## Cross-reference registry

<!-- RULE-XREF-OUT-BEGIN -->
| Source rule | Target rules |
|---|---|
| `DEV-007` | `DEV-072`, `GH-010` |
| `DEV-017` | `DEV-061`, `DEV-072`, `DOC-036`, `DOC-037`, `GH-011` |
| `DEV-063` | `CHAT-014`, `DEV-061`, `DEV-072` |
<!-- RULE-XREF-OUT-END -->

<!-- RULE-XREF-IN-BEGIN -->
| Target rule | Referenced by |
|---|---|
| `DEV-007` | `DEV-062`, `GH-010`, `GH-069` |
| `DEV-017` | `GH-010`, `GH-011` |
| `DEV-063` | `CHAT-014` |
<!-- RULE-XREF-IN-END -->

## Rule lifecycle

No cancelled or replaced rules in this book. IDs remain permanent.
