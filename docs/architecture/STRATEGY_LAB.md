# Strategy Lab — product, lifecycle and stage contract

**Status:** CURRENT SPECIALIST CONTRACT. Python owns automated jobs, with the existing native adapters and Model-C production boundary. Read the [architecture map](README.md) for the selected contracts; this is not an execution diary.

## OBJECTIVE

Provide an asynchronous Strategy Lab that:

- tests a domain or IP target without interference from the user's active Zapret2
  service;
- reports online progress by numbered stages;
- isolates candidate effects and preserves deterministic candidate ownership;
- searches native Zapret2 candidates adaptively instead of making family acceptance a
  hard reachability gate;
- confirms stability before recommending a strategy;
- can be interrupted without losing completed results;
- always cleans temporary runtime state;
- restores the exact initial Zapret2 service state;
- reports concise English or Russian results according to the OPNsense language;
- finishes within bounded operation/stage/job budgets;
- supports Extended TLS 1.2, HTTP, explicitly enabled QUIC candidates and configured UDP;
- keeps circular validation separate from discovery. Measured QUIC handshake and HTTP/3-response evidence
  remain distinct under the current browser reachability contract.

## NON-GOALS

The work package does not:

- use classic zapret/nfqws1 strategy syntax as a search source or translation input;
- allow unqualified/unattributed simultaneous different-candidate traffic;
- run multiple permanent dvtws2 instances;
- replace the permanent Traffic Strategy automatically;
- merge a recommended profile into saved settings automatically;
- infer arbitrary service endpoints without an explicit contract;
- treat a global success percentage as sufficient when a required endpoint fails;
- reopen A/B/C model selection because historical experiment text remains in the repository.

## HIGH-LEVEL FLOW

Diagnostics GUI
        ↓
start asynchronous Strategy Lab job
        ↓
return job_id immediately
        ↓
GUI polls read-only status and events
        ↓
acquire the shared lifecycle boundary
        ↓
record the exact initial Zapret2 state
        ↓
stop the normal Zapret2 runtime when it was running
        ↓
run capability and clean-baseline tests
        ↓
execute candidate probes under the selected Model-C runtime contract
        ↓
confirm stable candidates and form a shortlist
        ↓
clean every temporary process and rule
        ↓
restore the exact initial Zapret2 state
        ↓
publish complete or partial results


## JOB MODEL

The GUI uses an asynchronous job contract:

- start: validate input, create one job, return `job_id` immediately;
- status: read the current job state without mutating runtime;
- events: return/expose ordered progress records;
- cancel: request controlled interruption of the active job;
- result: return complete or partial stage results after mandatory cleanup.

Only one Strategy Lab job may be active. A second start request reports busy and does
not alter the active job.

The job continues if the Diagnostics page is refreshed or closed. Reopening the page
must discover the active job and resume status polling.

Recommended persistent runtime locations:

- `/var/run/zapret2-restyle/strategy-lab/` for active job state and control;
- `/var/log/zapret2/strategy-lab/` for detailed per-job logs;
- `status.json` for an atomically replaced current snapshot;
- `events.ndjson` for append-only ordered progress events.

State files never replace the lifecycle lock. They describe the job; they do not
serialize firewall or process mutation.

## LIFECYCLE OWNERSHIP

The user's active Zapret2 service must not influence Strategy Lab results.

Before baseline or candidate testing, Strategy Lab must:

1. Enter the same exclusive lifecycle boundary used by normal Zapret2 mutations.
2. Classify the initial service state as exactly RUNNING or STOPPED.
3. Reject incomplete or unknown initial state before test runtime mutation.
4. Record the active dvtws2 identity, supervisor identity, plugin-owned firewall state,
   and active runtime identity needed for restoration verification.
5. When initially RUNNING, stop the normal service through its approved service path.
6. Verify that normal dvtws2, supervisor processes, and plugin-owned rules are absent.
7. When initially STOPPED, verify that no normal runtime remains active.

Every exit path performs cleanup and restoration:

- normal completion;
- no strategy found;
- operation timeout;
- stage timeout;
- overall timeout;
- user cancel;
- worker TERM or HUP;
- candidate start failure;
- probe failure;
- internal error.

Final-state contract:

- initial RUNNING becomes fully RUNNING again;
- initial STOPPED remains fully STOPPED;
- temporary dvtws2 processes and temporary rules are absent;
- restoration failure produces `RESTORE_FAILED` and is never reported as a normal
  completed or canceled result.

The cleanup and restoration stage cannot be canceled by the user.

### Approved hybrid lifecycle architecture

**Owner-approved 29 November 2026; normative for S13/S15.** Ordinary Zapret2 service management and experimental Strategy Lab runtime are deliberately separate responsibilities. Only ordinary service Start/Stop/Status are shared with the [canonical service lifecycle](ZAPRET2_CANONICAL_SERVICE_LIFECYCLE.md). Lab remains an independent job orchestrator and owns its temporary candidate launches, probes, cancellation, timeouts and cleanup. Never route each experimental candidate through ordinary Start/Stop, compile experimental parameters into the ordinary release, or save them to Config as a side effect of testing. This separation is required, not an optional alternative.

- **One ordinary physical executor:** all ordinary Stop/Start operations, including Lab entry and restoration, delegate to the same guarded transition/owner selection in `zapret_service.sh`, with original inherited FD9. No Lab-private ordinary Common/legacy selection, alternate Boot fallback, second ordinary process/IPFW writer, nested lifecycle lock, recursive public CLI invocation or automatic `--force`. Mode-specific implementation remains behind the common selector. The temporary Lab engine is not an ordinary service owner.
- **One exclusive boundary:** retain original FD9 across initial classification, durable snapshot, ordinary Stop, experiments, Lab cleanup, restoration and final verification. Apply, Auto Restart, package/update/setup and other ordinary mutations cannot race the job or restart ordinary Zapret2 while Lab owns the boundary. During interrupted-job/boot recovery, re-acquire and attest original FD9 and durable ownership before mutation; never infer a held lock from a state file.
- **Record before Stop:** distinguish actual verified RUNNING/STOPPED from the saved `Enabled` policy. Persist the initial state, whether restoration is required, job identity/phase, previous ordinary release/owner and the semantic evidence needed to verify restoration in the existing Lab job lifecycle record/snapshot (`lifecycle-snapshot.json` and existing associated state). Use atomic, crash-durable publication before ordinary Stop, including durable storage/recovery across reboot; a volatile `/var/run` copy alone does not satisfy this requirement. Reuse existing owners and records rather than inventing a parallel journal; exact storage placement/schema must be reconciled with existing recovery/retention contracts during implementation. Do not write `config.xml` or toggle `Enabled` to remember or temporarily stop the service.
- **Stop before testing:** if initially RUNNING, call the shared ordinary Stop, including normal supervisor/engine shutdown and Auto epoch/N/P2 retirement; require verified STOPPED, no ordinary child or monitor/respawn and no active ordinary IPFW rules before baseline or candidate execution. If initially STOPPED, verify that state without a redundant mutating Stop. INCOMPLETE/UNKNOWN, unverified ownership, or failed Stop must refuse experiments and preserve the recovery evidence; only existing guarded restoration may resolve an interrupted transition.
- **Isolate experiments:** Lab uses job-owned temporary arguments, files, processes and only active Lab IPFW 19100–19131; ordinary service uses 19000–19099. Neither may mutate foreign rules or future-only 19140–19200. No ordinary process is allowed to run concurrently with experimental runtime. With valid saved WAN and installed engine, initially STOPPED Lab remains independent of ordinary sealed manifest, prior Start and nonempty user Strategy (G05/G08).
- **Cleanup before restoration:** for completion, no strategy found, cancel, timeout, failure and interrupted recovery, stop and verify removal of all Lab-owned temporary processes/resources and rules first. If cleanup cannot be verified, do not start ordinary Zapret2; preserve evidence and report restoration failure. Cleanup/restoration is not cancelable.
- **Restore the initial actual state:** only an initially verified RUNNING job is entitled to restore ordinary service through the shared guarded Start after cleanup and re-attestation. An initially STOPPED job must never start the ordinary service as a Lab side effect, including recovery. A reboot/crash must use the existing guarded recovery path and durable job evidence to resolve pending restoration before any conflicting normal activation; do not silently guess from Enabled or override normal boot policy outside a pending Lab operation. Do not mask an uncertain Start/Stop with an alternate launcher, force or blind retries. Recovery may resume only after proof of the exact admissible state under the shared transition.
- **Semantic acceptance:** verify the final actual RUNNING or STOPPED, exactly one ordinary dvtws2 and its supervisor when RUNNING (none when STOPPED), preserved effective saved Config/strategy, scoped normal and foreign IPFW, clean Lab runtime and required Auto retirement. Legitimate new PID/generation/epoch and generation-specific argv paths may differ after canonical Start; prove semantic equivalence with authoritative references, not a blanket relaxation of `runtime_args_hash` or status-only check. Stage 90 must report verified restoration; Stage 99 must truthfully reflect the whole job. Unconfirmed restoration remains `RESTORE_FAILED`; manual repair is not Lab PASS.

**Why this boundary:** sharing ordinary Start/Stop eliminates duplicate ownership, Auto retirement, IPFW and error handling, while keeping temporary candidate execution independent avoids imposing sealed ordinary runtime prerequisites and ordinary-start overhead on each probe. The same separation is portable to pfSense. Existing job receipts, RU/EN lifecycle errors, and the prestart WAN contract remain supported. The architecture decision is accepted; code/CI/native and owner-live acceptance are separate.

#### Pending restoration record: implementation contract

For the supported installed OPNsense 26.7 storage layout, use the existing plugin-owned `/var/db/zapret2-restyle/strategy-lab` namespace as the proposed durable location for the original lifecycle records, with distinct automated-job and circular-session subdirectories and validated job identifiers. This is not a second lifecycle journal and does not move the full experimental runtime. OPNsense [26.7.6 boot script](https://github.com/opnsense/core/blob/26.7.6/src/etc/rc.subr.d/var) removes files from `/var/run` and mounts the optional memory filesystem on `/var/log`, not `/var/db`. Reject unsupported volatile/read-only/foreign storage before ordinary Stop; actual reboot and filesystem qualification remain required. The existing exact purge root includes `/var/db/zapret2-restyle`; normal uninstall, protected update and purge must retain their approved distinct behavior. Do not store this state in Config, upstream git, or a separate SQLite/operation database. pfSense must qualify its own persistent storage adapter rather than inherit this path assumption.

- Relocate the authoritative existing `lifecycle-snapshot.json`, `lifecycle-final.json` and `lifecycle-restoration.json` records, rather than creating an independently authoritative copy. Snapshot identity includes record schema, job/session namespace and ID, actual initial state, restoration obligation, sealed ordinary owner/release identity when applicable and semantic evidence. The existing status.json/state.json projection may report those facts, but is not recovery authority; `active.job` and `active.session` remain UI/process discovery pointers. Never treat old volatile PID files, an Enabled flag, or the disappearance of those pointers as evidence of completed restoration.
- Publish the immutable initial snapshot under the existing inherited FD9 before allowing ordinary Stop or experimental mutation: validate rooted path/owner/type, no symlink or unexpected hard link, strict bounded canonical content, file fsync, atomic rename, directory fsync (including new namespace creation), readback and equality. A failure to establish that barrier refuses entry. No fallback to legacy status-only on a native failed attestation. Use the existing atomic state machinery where appropriate but never suppress a durability error.
- A published snapshot without an exact linked, durable, verified restoration receipt is unresolved, independently of UI terminal state. The existing restoration receipt must bind the original snapshot identity/digest and final verified semantic evidence; a failure receipt must not resolve it. Publish the verified final evidence and receipt in order, then allow normal job finalization. Unknown, malformed, multiple unresolved or incompatible records fail closed; no guessing by timestamps, latest pointer or Enabled. Preserve an unresolved obligation even if the ordinary GUI result is RESTORE_FAILED/idle. Retention may remove only verified resolved record groups under the existing retention contract and a serialized ownership boundary; never prune unresolved records or rely on a volatile directory scan after reboot.
- At ordinary mutation admission and boot, inspect unresolved records under original FD9, not a second lock or recursive public CLI. Resolve only the exact authorized pending Lab job via the existing recovery worker/ordinary transitions, after establishing temporary runtime cleanup and proving the appropriate initial or linked successor. If an initially RUNNING owner is already correctly restored, attest it without an additional Start; if STOPPED was initial, never start it as a consequence of recovery. A failed first Start, incomplete state, foreign process, unverified cleanup or unsupported reboot preimage remains blocked until guarded recovery or explicit supported review. Do not automatically replay an uncertain action. If a boot recovery resolves a pending job, consume its result and do not immediately perform an unrelated second activation; with no pending Lab obligation preserve normal boot policy. The existing schema3 cold retirement/recovery and saved Start proof must be reused, not bypassed when PID files disappear.
- Acceptance is a single R3 functional block: initial durable publication/readback and both namespaces; fault at each durability boundary before Stop; interrupted worker before/after Stop, after Start before receipt, and cleanup/Start failure; real reboot with both initial states, no pending boot, stale/corrupt/conflicting evidence, retention and normal uninstall/update/purge behavior; no ordinary/temporary overlap, no Config writes, one FD9, protected own/foreign IPFW, and G05/G08 without a prior ordinary manifest. Source tests alone do not prove a reboot. Do not silently ship a partially wired persistence helper or claim GO until guarded discovery/replay is integrated and tested.

## CANCEL CONTRACT

The GUI provides a separate `Stop test` / `Прервать тест` control.

Cancel behavior:

1. Record a cancel request for the active `job_id`.
2. Stop or terminate the currently running probe within its bounded operation timeout.
3. Stop the temporary candidate dvtws2 when one exists.
4. Remove temporary candidate firewall rules and runtime files.
5. Preserve every result from stages completed before cancellation.
6. Mark the interrupted and all remaining unexecuted user-visible stages as skipped due
   to cancellation.
7. Execute the full cleanup and restoration stage.
8. Produce a partial report rather than an error.

Approved user-visible skipped messages:

Russian:
`SKIPPED — отменено`

English:
`SKIPPED — canseled`

The exact approved English spelling above is retained as the current product text.
Internal state keys may use conventional machine-readable spelling, but the displayed
message follows the approved text until the owner changes it.

## NUMBERED STAGES

00 — Target initialization

- validate domain or IP input;
- normalize the target;
- register required endpoints;
- select standard or extended mode;
- create the job and initial stage table.

10 — Lifecycle lock and snapshot

- enter the shared lifecycle boundary;
- classify initial Zapret2 state;
- record runtime, process, supervisor, and firewall evidence required for restoration.

20 — Stop normal Zapret2

- stop the service when initially running;
- verify absence of normal dvtws2, supervisor, and plugin-owned rules;
- leave an initially stopped service stopped.

30 — Network capability precheck

- verify IPv4 control connectivity;
- determine whether usable IPv6 routing/connectivity exist;
- perform the fixed QUIC/IPv4 precheck;
- record IPv6/QUIC capability evidence; Stage-30 QUIC does not decide whether
  explicitly enabled Stage-80 QUIC candidate search runs.

40 — Clean target baseline

- resolve/pin required target addresses;
- test the target without Zapret2;
- determine whether direct TLS 1.3 already works;
- record results for every required endpoint;
- if all required endpoints pass, return `TARGET_ACCESSIBLE`, skip subsequent search
  and Extended work, and execute Stage 90. Enable QUIC does not override this early exit.

50 — Low-cost TLS 1.3 reconnaissance

- run inexpensive native-Zapret2 seed candidates;
- record pass/fail evidence and technique/family tags;
- use evidence for Stage-60 ordering, never as a hard branch allowlist.

60 — Adaptive TLS 1.3 candidate search

- explore compatible native-Zapret2 neighbors/stronger branches according to current
  evidence, cost and remaining budget;
- permit stronger variants after a simple representative failed;
- stop expansion when enough strong candidates exist or the stage budget is exhausted;
- preserve all results already obtained;
- execute normal production candidate work under the selected Model-C runtime contract.

70 — Stability confirmation

- run sequential fresh-connection checks for the best candidates;
- require each required endpoint to pass 3 of 3 attempts;
- fail fast after the first attempt that makes 3/3 impossible;
- reject unstable candidates.

80 — Extended protocol testing

- TLS 1.2;
- plain HTTP;
- QUIC candidates when Enable QUIC is ON and target identity is sufficient;
- arbitrary UDP when a non-web UDP target is explicitly configured;
- additional approved URIs/endpoints.

The fixed IPv4 UDP/443 QUIC precheck is diagnostic only; Stage 80 is governed by
[explicit QUIC control](STRATEGY_LAB_QUIC_CONTROL.md). The current candidate probe is
OpenSSL QUIC handshake, not HTTP3 GET.

85 — Shortlist and recommendation

- normally select the best two to three stable candidates when available;
- rank by required-endpoint coverage, stability, simplicity and minimal traffic modification;
- recommend candidate number 1.

90 — Cleanup and exact restoration

- stop temporary probes/dvtws2;
- remove temporary rules/runtime state;
- restore RUNNING to RUNNING or STOPPED to STOPPED;
- verify processes, supervisor and firewall state.

99 — Final report

- construct complete/partial report only from recorded stage results;
- report restoration explicitly;
- never discard completed data because a later stage was canceled/timed out.

## STAGE AND JOB STATUSES

User-visible stage statuses:

- `PASS` — stage completed and produced a valid result;
- `FAIL` — tested network condition/strategy failed;
- `TIMEOUT` — stage exhausted its budget;
- `SKIPPED` — not applicable/canceled before execution;
- `ERROR` — internal/infrastructure failure prevented a valid stage result.

A negative network result is `FAIL`, not `ERROR`. Model-C infrastructure/readiness/
attribution/rendering failure is not silently rewritten as candidate network FAIL.

Internal job outcomes may distinguish:

- `COMPLETED`;
- `PARTIAL`;
- `TIMEOUT`;
- `NO_STRATEGY`;
- `TARGET_ACCESSIBLE`;
- `RESTORE_FAILED`;
- `ERROR`.

Cancellation produces a partial normal result after restoration.

## ONLINE PROGRESS OUTPUT

The GUI polls job state approximately once per second and shows useful current progress,
not only a spinner.

The snapshot may include:

- current stage number/name/status;
- current operation;
- active candidate and technique/family tags;
- candidate index/count;
- endpoint being checked;
- completed endpoint results;
- Stage-50 evidence / working candidate count;
- cancel requested state;
- cleanup/restoration state.

Detailed timing may be stored for diagnostics/timeout enforcement. The approved short
report does not display elapsed time.

## TARGET AND ENDPOINT MODEL

Supported target types:

- domain;
- IP address for a protocol with explicit port/probe contract.

A domain job contains:

- one primary target;
- one or more explicitly defined required endpoints;
- no more than two different endpoints tested concurrently during screening;
- one selected candidate identity shared by those endpoint requests.

The system does not guess unrelated `www`, CDN, API or application hosts. Additional
endpoints are explicit inputs/approved built-in service definitions.

A candidate passes only when every required endpoint passes. Optional endpoints may add
information but cannot compensate for a failed required endpoint.

For a destination IP representing a TLS service, hostname/SNI remain explicit. A raw IP
URL must not silently replace service hostname identity.

## PROBE AND VALIDATION CONTRACT

Web probes use explicit settings:

- explicit IPv4/IPv6 selection;
- exact TLS min/max version where relevant;
- HTTP/1.1 for primary search unless separately approved;
- bounded redirects;
- retry disabled;
- bounded connect/request timeout;
- fresh-connection guarantee;
- bounded response download;
- recorded exit status/remote address/protocol/status/size where supported.

No `-k` certificate bypass is used for Strategy Lab validation.

Current mass discovery uses bounded GET-4K, selected by the `_5/_6` measurement cycle.
HEAD/GET-1 did not justify a production change. Current publication performs one deep replay of each selected full profile after the
primary 3/3 stability stage; see [unified shortlist](STRATEGY_LAB_UNIFIED_SHORTLIST.md).
The 16-KiB depth criterion is separate from reachability of a short complete resource.

Stability confirmation remains sequential/fresh and fail-fast under its current contract.

Model C may execute multiple logical candidates through compatible physical segments,
but every probe must remain deterministically attributable to exactly one candidate.
See `docs/architecture/STRATEGY_LAB_MODEL_C.md`.

## FIXED QUIC PRECHECK

The QUIC precheck is fixed and not configurable:

- control host: `yandex.ru`;
- port: `443`;
- IP family: IPv4;
- protocol: QUIC;
- ALPN: `h3`;
- timeout: 2 seconds;
- success determined only from command exit status.

The runtime does not:

- inspect output to override exit status;
- test OpenSSL `-quic` support before the precheck;
- search local PF/IPFW rules for UDP/443 blocking;
- repeat against another provider-selected host.

PASS/FAIL is handshake capability evidence only. It neither enables nor vetoes the
explicitly selected Extended QUIC candidate branch and does not prove HTTP3 GET.

## Laboratory IPv6 scope

The opt-in IPv6 selector and per-family eligibility/budgets are current shipped requirements under [DS-25/DS-26](ZAPRET2_EXCLUDE_IPSET_SPEC.md). OFF is IPv4-only; ON permits independently pinned eligible IPv4/IPv6 endpoints. A checked box alone does not extend a single-family job budget. Do not restore the former IPv4-only target restriction. Evidence limits and the owner's live IPv6 waiver remain in [PROJECT_STATE](../PROJECT_STATE.md).

## IPV6 POLICY

AAAA records alone do not prove IPv6 availability.

IPv6 testing requires usable IPv6 routing and successful control connectivity. When unavailable:

- IPv6 target probes are skipped;
- IPv6 candidate strategies are skipped;
- IPv4 testing continues.

## DNS FACT BOUNDARY

The historical local/container DNS problem is **closed**. DNS used to be slow/unreliable,
but the owner fixed it. Treat DNS as currently working.

Existing bounded DNS operation handling remains an implementation containment mechanism;
it is not evidence that DNS is currently broken. Reopen a DNS diagnosis only on fresh
direct reproducible evidence, not an old log, old timeout, historical document or new-chat
memory gap.

## TIMEOUT / BUDGET POLICY

All operations remain bounded and preserve this containment hierarchy:

`operation/candidate work <= stage parent <= finite job parent`.

The ordinary Stop wrapper must cover the complete original FD9 Stop, including Auto epoch retirement after physical engine/IPFW shutdown. Native CI #46266436436 observed wrapper rc124 and 10,676 ms full Stage20 adapter duration at the former 10-second budget, followed by STOPPED with the existing epoch admission refused rc69. Use a separate bounded default of 120 seconds, matching the ordinary restoration budget; the search deadlines and probe/candidate budgets do not change. This is a measured boundary correction, not a guarantee of unbounded retirement. A nonzero wrapper result is still an error, no automatic repeat or new Start authority; preserve unresolved intent. Native qualification of the corrected bound remains required.

The ordinary restoration Start wrapper is a separate bounded operation, not an experimental candidate probe. The default 120-second budget covers the original saved-Start orchestration and terminal readback; it does not authorize retry or acceptance of a nonzero wrapper exit. A timed-out transition retains its unresolved durable intent, and later recovery requires exact proof. The historical 45-second limit proved insufficient for at least one installed bound RUNNING Lab wrapper (rc124 with a subsequently observed committed RUNNING successor); the new budget requires exact native qualification.

Current Stage-60/job parent-budget ownership is the implemented `eligible-families-v2` policy
documented in `docs/architecture/STRATEGY_LAB_ADAPTIVE_BUDGET.md`. Admission uses remaining
absolute budget and cleanup/restoration remain bounded/mandatory.

Historical fixed numeric stage/job values and the `_31/_32` measurement plan are retained
in prior patch/decision/evidence records as implementation history; they do not override
the current adaptive-budget contract.

A previously observed admission concern involved the retired `C -> B` fallback transition.
Current Model-C-only timeout/deadline defects require concrete evidence; the retired
fallback is not an optimization target.


## STRATEGY SEARCH MODEL

The search space uses native Zapret2 mechanisms. Technique/family tags may include:

- multisplit;
- multidisorder;
- seqovl;
- fake;
- fake plus split;
- syndata;
- hostfakesplit.

Stage 50 may test inexpensive representatives, but PASS/FAIL is only evidence. Stage 60
must not use accepted-family set as a reachability gate.

Adaptive exploration may cover:

- split positions;
- seqovl values;
- semantically compatible BLOB-free, built-in, inline and installed external resources;
- repeats;
- out-range;
- other native Zapret2 parameters represented by `CandidateSpec`.

Classic zapret/nfqws1/dvtws/winws examples are not used as candidate/translation input.
Community presets are ordering evidence, not proof for the current provider/target/path.
Known native/owner-proven strategies form a golden corpus for CandidateSpec/resource/graph
representability; historical success changes priority only, never removes graph reachability.

## CANDIDATE RUNTIME ISOLATION — MODEL C SELECTED

Candidate effect must always be isolated and attributable.

A/B/C selection is closed:

- Model A — cold correctness/reference implementation;
- Model B — explicit warm/reference implementation; some helpers are reused by Model C;
- Model C — selected normal production Stage-60 runtime.

Normal production has no `Model C -> Model B -> Model A cold` replay since `_13`.
A Model-C infrastructure failure is a bounded structural error.

Model C must preserve:

- exact candidate results/identity;
- deterministic source-port-qualified routing/attribution;
- no cross-candidate state leakage;
- logical planner batch identity even when physical profile-compatible segmentation is required;
- bounded cancellation/cleanup/restoration;
- current readiness proof.

Historical A/B/C experiment documentation is retained as evidence for how Model C was selected.
It cannot reopen the selection question.

## SCREENING, EXPANSION, AND STABILITY

Reconnaissance:

- inexpensive native seeds produce candidate-local evidence;
- technique/family labels remain diagnostic metadata;
- rejected representative does not reject stronger related candidates.

Adaptive expansion:

- schedule graph neighbors according to cost/current evidence;
- simple success prioritizes nearby stable/simple variants;
- simple failure may open stronger compatible combinations;
- stop when enough strong candidates exist or budget is exhausted;
- preserve candidates found before budget exhaustion/cancellation.

Stability confirmation:

- sequential fresh connections;
- three attempts per required endpoint under the current stability contract;
- every required endpoint must pass required attempts;
- stop further attempts when required success becomes impossible;
- combined percentage never hides a failed required endpoint.

## SHORTLIST AND RANKING

The normal target is up to three strong stable strategies when enough candidates exist.
A truthful smaller shortlist is valid.

Ranking order:

1. every required endpoint passes;
2. stability across repeated fresh connections;
3. no detected control/collateral regression;
4. simpler strategy structure;
5. minimal traffic modification;
6. lower fake/repeat requirements;
7. TTL/AutoTTL only when simpler strategies do not work;
8. complex multi-step chains only when required.

Strategy number 1 is the recommendation. Strategy Lab never overwrites/merges saved Traffic Strategy.

## EXTENDED MODE

Extended branches may include:

- TLS 1.2;
- plain HTTP;
- approved URI paths;
- explicitly enabled QUIC UDP/443 candidates;
- arbitrary UDP with explicit port/probe contract.

TLS 1.1 is outside normal interface unless separately approved. The fixed IPv4 UDP/443
QUIC precheck remains diagnostic evidence only. Generic UDP is never reported as QUIC.

## CIRCULAR LIVE VALIDATION

Circular validation is a separate second-stage bounded lifecycle transaction.

It:

- receives eligible stable shortlist results;
- builds a temporary target-scoped profile;
- allows browser/application validation;
- provides its own Stop control;
- never modifies permanent Traffic Strategy;
- cleans temporary runtime and restores initial service state.

Circular validation and automated Strategy Lab jobs cannot run concurrently because they
share the lifecycle lock. Its eligibility/TTL behavior is controlled by the current
circular contract; historical discovery winner targets do not force Strategy Lab to
manufacture extra winners.

## BILINGUAL SHORT REPORT CONTRACT

Language selection follows active OPNsense document language:

- English default/fallback for non-`ru*`;
- Russian when language begins with `ru`;
- no plugin-specific language selector.

Messages use stable keys with variable substitution. The examples below retain the
initial report vocabulary. Current QUIC presentation is owned by
[QUIC control](STRATEGY_LAB_QUIC_CONTROL.md) and the current
[browser reachability contract](STRATEGY_LAB_BROWSER_HTTP.md). Older report examples
retain their literal vocabulary and do not force a negotiated TLS 1.3 claim.

Target:

EN:
`PASS — Target: telegram.org; type: domain; endpoints: telegram.org, web.telegram.org; mode: standard.`

RU:
`PASS — Цель: telegram.org; тип: домен; endpoints: telegram.org, web.telegram.org; режим: основной.`

Normal service stopped:

EN:
`PASS — The Zapret2 service has been stopped.`

RU:
`PASS — Служба Zapret2 остановлена.`

Network capability, restricted:

EN:
`PASS — IPv4 is available; IPv6 is unavailable; QUIC/IPv4 is blocked; IPv6 is unavailable; QUIC strategy search is enabled.`

RU:
`PASS — IPv4 доступен; IPv6 недоступен; QUIC/IPv4 закрыт; IPv6 недоступен; подбор QUIC-стратегий включён.`

Network capability, full:

EN:
`PASS — IPv4, IPv6, and QUIC/IPv4 are available.`

RU:
`PASS — IPv4, IPv6 и QUIC/IPv4 доступны.`

Clean baseline:

EN:
`PASS — DNS: OK; direct TLS 1.3 connection failed.`

RU:
`PASS — DNS: OK; прямое TLS 1.3-соединение не установлено.`

Rejected families:

EN:
`PASS — multisplit, multidisorder, and fake were rejected.`

RU:
`PASS — multisplit, multidisorder и fake были отклонены.`

Accepted families:

EN:
`PASS — multisplit, multidisorder, and fake were accepted.`

RU:
`PASS — multisplit, multidisorder и fake были приняты.`

Candidate expansion:

EN:
`PASS — Tested 18 variants across three working families; found 6 candidates that opened both endpoints.`

RU:
`PASS — Проверено 18 вариантов в трёх рабочих семействах; найдено 6 кандидатов, открывающих оба endpoints.`

Early expansion stop:

EN:
`PASS — Enough working candidates were found; further parameter testing was stopped.`

RU:
`PASS — Получено достаточно рабочих кандидатов; дальнейший перебор параметров остановлен.`

Stability passed:

EN:
`PASS — Three candidates passed stability testing: each endpoint was opened successfully 3 out of 3 times.`

RU:
`PASS — Три кандидата прошли проверку устойчивости: каждый endpoint успешно открыт 3 из 3 раз.`

Stability filtered:

EN:
`PASS — Three of 6 candidates confirmed stability; the remaining candidates produced unstable results.`

RU:
`PASS — Из 6 кандидатов три подтвердили устойчивость; остальные дали нестабильные результаты.`

Extended mode not requested:

EN:
`SKIPPED — Extended testing was not requested.`

RU:
`SKIPPED — Расширенное тестирование не запрашивалось.`

Extended web results:

EN:
`PASS — TLS 1.2 and HTTP were tested; 2 additional profiles were found. QUIC strategy results are reported separately; IPv6 is unavailable.`

RU:
`PASS — TLS 1.2 и HTTP проверены; найдено 2 дополнительных профиля. результаты QUIC показаны отдельно; IPv6 недоступен.`

UDP result:

EN:
`PASS — One working profile was found for the UDP target; QUIC profiles were not tested.`

RU:
`PASS — Для UDP-цели найден один рабочий профиль; QUIC-профили не проверялись.`

Shortlist:

EN:
`PASS — Three strategies were selected; strategy No. 1 is recommended because of its 3/3 stability and minimal traffic modification.`

RU:
`PASS — Выбраны 3 стратегии; №1 рекомендована из-за устойчивости 3/3 и минимального количества модификаций трафика.`

Restore running:

EN:
`PASS — Temporary processes and rules were removed; the original Zapret2 service was restarted and is fully operational.`

RU:
`PASS — Временные процессы и правила удалены; исходная служба Zapret2 снова запущена и полностью исправна.`

Restore stopped:

EN:
`PASS — Temporary processes and rules were removed; Zapret2 was left in its original stopped state.`

RU:
`PASS — Временные процессы и правила удалены; Zapret2 оставлен в исходном остановленном состоянии.`

Final result:

EN:
`COMPLETED — The target is blocked without bypass. Three stable strategies were found that open all required endpoints. Strategy No. 1 is recommended. The original Zapret2 state was restored.`

RU:
`COMPLETED — Цель заблокирована без обхода. Найдены 3 устойчивые стратегии, открывающие все обязательные endpoints. Рекомендована стратегия №1. Исходное состояние Zapret2 восстановлено.`

Cancellation skip:

EN:
`SKIPPED — canseled`

RU:
`SKIPPED — отменено`

Recommended message keys:

- `target_initialized`;
- `service_stopped`;
- `network_ipv4_only`;
- `network_full`;
- `baseline_tls_failed`;
- `families_rejected`;
- `families_accepted`;
- `candidates_found`;
- `candidate_limit_reached`;
- `stability_passed`;
- `stability_filtered`;
- `extended_skipped`;
- `extended_web_passed`;
- `udp_profile_found`;
- `shortlist_ready`;
- `service_restored_running`;
- `service_restored_stopped`;
- `test_completed`;
- `stage_canceled`.


## Governance and historical context

Delivery/verification scope follows the canonical DEV/GH rules selected by [AGENTS](../../AGENTS.md), rather than a second policy in this subsystem. [Current facts](../PROJECT_STATE.md) and [handoff](../START_HERE.md) own progress. Old measurements, patch sequencing and former status text are complete in the [historical source](/docs/history/stages/documentation-2026-11-13/snapshots/architecture/STRATEGY_LAB.md).
