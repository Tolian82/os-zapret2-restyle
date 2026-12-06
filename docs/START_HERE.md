# os-zapret2-restyle — current handoff

[PROJECT_STATE](PROJECT_STATE.md) · [DOCUMENTATION_RULES](DOCUMENTATION_RULES.md) · [PROJECT_PRINCIPLES](PROJECT_PRINCIPLES.md) · [DEVELOPMENT_PLANNING](DEVELOPMENT_PLANNING.md) · [TESTING_RULES](TESTING_RULES.md) · [CHAT_RULES](CHAT_RULES.md) · [GITHUB_PUBLICATION](GITHUB_PUBLICATION.md) · [ROADMAP](ROADMAP.md) · [INDEX](INDEX.md).

## Current boundary — 6 December 2026: S13 GO, S14 ACTIVE

Continue on `draft/tz6v5-s10-integration-repair`: `v0.6.5_242` (`VERSION=0.6.5`, `PLUGIN_REVISION=242`). Prospective `os-zapret2-restyle-0.6.5_242.pkg` is NOT an owner-published package. Document reconciliation base [ef742c26](https://github.com/Tolian82/os-zapret2-restyle/commit/ef742c268cfc789c030709044cbac0c29bd1a87a); accepted `main` remains `f4d059292b0729b9fed9563401476a87e60aad5e` (_241). No main merge or owner installation before the approved G2 boundary. See [current evidence and limits](PROJECT_STATE.md), [S13 #1365](https://github.com/Tolian82/os-zapret2-restyle/issues/1365) and [active S14 #1371](https://github.com/Tolian82/os-zapret2-restyle/issues/1371).

G05/G06 retain their scoped native GO. G03, G07 and both Schema3 matrix jobs subsequently passed with exact attribution recorded in [PROJECT_STATE](PROJECT_STATE.md); G07 test-only correction `3da7e3ec` is the published draft HEAD. This local RL4 candidate extends the original managed WAL/CAS/Config route to bounded inactive-only batches, with original FD9, Config writer and P2 ownership, complete release projection, per-member inode pins, reverse rollback and unchanged 8192-byte WAL budget. Local 35 journal + 6 focused source tests and native-canary source self-test passed; native batch acceptance is OPEN. No package or main merge. Changed-candidate Reload Check, protected error/RU-EN delivery, special WAN parity, negative default policy and remaining force/Lab boundary evidence remain OPEN.

## One next action

Publish the locally verified RL4 batch candidate on an isolated exact-SHA branch after required source publication checks; qualify the new real two-inactive-list SAVE_ONLY journey and relevant original CAS recovery on available admitted native resources. Keep GitHub, TNAS and Jenkins eligibility/parallelism under [mandatory parallel execution](TESTING_RULES.md#mandatory-parallel-execution). Do not repeat unchanged accepted cases solely for utilization or treat local filesystem fault injection as native PASS. Continue independent outstanding S14 requirements without moving main or publishing an owner package. See [#1371](https://github.com/Tolian82/os-zapret2-restyle/issues/1371).

## Minimum specialist reading

For S14 continuation, read the approved [TZ_6v5](architecture/TZ_6v5.md) and [S00–S20 functional-block plan](architecture/ZAPRET2_TZ6V5_STEP_BY_STEP_PLAN.md) through EOF; select other specialist evidence by the actual affected entrypoint. The one-time historical relocation is recorded in [6 December archive](history/stages/documentation-2026-12-06/README.md); both former full documents are preserved there exactly and are Level 3, not additional current instructions.
