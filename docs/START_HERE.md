# os-zapret2-restyle — current handoff

[PROJECT_STATE](PROJECT_STATE.md) · [DOCUMENTATION_RULES](DOCUMENTATION_RULES.md) · [PROJECT_PRINCIPLES](PROJECT_PRINCIPLES.md) · [DEVELOPMENT_PLANNING](DEVELOPMENT_PLANNING.md) · [TESTING_RULES](TESTING_RULES.md) · [CHAT_RULES](CHAT_RULES.md) · [GITHUB_PUBLICATION](GITHUB_PUBLICATION.md) · [ROADMAP](ROADMAP.md) · [INDEX](INDEX.md).

## Current boundary — 11 December 2026: S13 GO; S14 ACTIVE; isolated R3 review

The protected integration destination remains `draft/tz6v5-s10-integration-repair@611acac8` (`v0.6.5_242`). This unmerged **review-only** candidate has `v0.6.5_246`, `VERSION=0.6.5`, `PLUGIN_REVISION=246` and prospective **unbuilt/unpublished** `os-zapret2-restyle-0.6.5_246.pkg`. Current protected `main@6e7d717c` is source-only `v0.6.5_245` and does not contain this S14 product. No owner device or published testing package changed.

This review preserves the existing [clean R3 integration](https://github.com/Tolian82/os-zapret2-restyle/commit/e4676f0a5a72d391c7eb9e3d76848f97366d34a7), including accepted installed S14.4 RU/EN diagnostics and the known S10–S13 integrated source. It adds the separately Source-qualified [pre-module IPFW default-accept refusal](https://github.com/Tolian82/os-zapret2-restyle/actions/runs/48820417855), and the [FreeBSD base-make/gmakeless official package routes](https://github.com/Tolian82/os-zapret2-restyle/actions/runs/48842647761), while retaining the **last-approved original** `compatibility.json` signed-source/ELF SHA pins. Those pins refuse the changed signed FreeBSD `latest` artifact; this is an unresolved supply-chain admission gate, not a reason to bypass provenance. The separately isolated signed-pin [test candidate](https://github.com/Tolian82/os-zapret2-restyle/commit/f8f95d67e066573a5696489920ad40bbff56c6f1) is not release approval. Source CI on this combined R3 head and its installed native acceptance remain OPEN until observed.


G05/G06 retain their scoped native GO. G03, G07 and Schema3 evidence is recorded in [PROJECT_STATE](PROJECT_STATE.md). Product checkpoint [31b0ded0](https://github.com/Tolian82/os-zapret2-restyle/commit/31b0ded0dae93c7d676c853477fcc2793b914c6e) has installed G06 HTTP/2 FormData+JSON PASS (large Voice Validate/Save Draft/Preview/Apply and Strategies Preview/Apply, unchanged-list omission and stale snapshot refusal). Schema3 exact `d5c8cdbf` confirms normal two-inactive-list SAVE_ONLY with unchanged PID, original WAL/FD9 and complete release projection, plus RUNNING Auto/force/rollback. Native batch partial-write recovery remains OPEN; local real-file fault evidence is not native PASS. Upstream HTTP/1.1 framing failure remains outside this correction. No owner package or main merge.

## One next action

Qualify the **exact combined S14/R3 review tree** with the existing focused parallel Source checks; preserve prior accepted D16/D17, Auto/Voice/FD9/Config, installed HTTPS, and IPFW proof boundaries. Independently read the terminal outcome of the separate disposable [signed-pin gmakeless installed test](https://github.com/Tolian82/os-zapret2-restyle/actions/runs/48843601966); do **not** transfer its result to a different R3 product tree or call it full S14/CLEAN. The frozen signed `private_curl` pin has not been approved for change: reconcile that separate owner/admission decision before final exact-product native build, mandatory ZFS/CLEAN, single G2 integration PR, `main` merge, publishing any `.pkg`, or owner installation. Do not retry unqualified TNAS Native #154.

**Routing:** Jenkins/TNAS admission and required ZFS/CLEAN must be verified from actual current Gateway/control receipts; historical status and a successful GitHub UFS guest cannot substitute for them. The real current blocker/GO decision drives any new Native launch. Protected working `draft/tz6v5-s10-integration-repair`, `main`, published packages and owner device remain unchanged by the review-only branch.


## Minimum specialist reading

For S14 continuation, read the approved [TZ_6v5](architecture/TZ_6v5.md) and [S00–S20 functional-block plan](architecture/ZAPRET2_TZ6V5_STEP_BY_STEP_PLAN.md) through EOF; select other specialist evidence by the actual affected entrypoint. The one-time historical relocation is recorded in [6 December archive](history/stages/documentation-2026-12-06/README.md); both former full documents are preserved there exactly and are Level 3, not additional current instructions.
