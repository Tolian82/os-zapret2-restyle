# GitHub rules — Правила работы с GitHub

**Status:** CANONICAL · MANDATORY LEVEL 1
**Updated:** 2026-12-06

This is the normative home for GitHub repository access, branches, PRs, queue/trigger governance, merges, testing packages, full releases and repository hygiene. Test selection, verification and native CI qualification have moved without renumbering to [TESTING_RULES.md](TESTING_RULES.md); block planning is in [DEVELOPMENT_PLANNING.md](DEVELOPMENT_PLANNING.md).

Other canonical rule domains:

- [`DEVELOPMENT_PLANNING.md`](DEVELOPMENT_PLANNING.md) — specification, planning and functional-block execution;
- [`TESTING_RULES.md`](TESTING_RULES.md) — risk, verification, acceptance and CI test selection.

- [`DOCUMENTATION_RULES.md`](DOCUMENTATION_RULES.md) — documentation governance (`DOC-*`);
- [`PROJECT_PRINCIPLES.md`](PROJECT_PRINCIPLES.md) — project-development/version/product rules (`DEV-*`);
- [`CHAT_RULES.md`](CHAT_RULES.md) — owner/assistant communication semantics (`CHAT-*`).

Read this file completely before GitHub mutation.

## Quick route by task

- access and preflight: `GH-001`–`GH-008`;
- branch and PR scope: `GH-010`–`GH-015`;
- validation and CI: [TESTING_RULES.md](TESTING_RULES.md), `GH-016`–`GH-023`, `GH-062` (mandatory local fast preflight before PR/full CI);
- Actions queue/trigger governance: `GH-066`–`GH-068`, `GH-070`; scope, native qualification and budgets: [TESTING_RULES.md](TESTING_RULES.md), `GH-069`, `GH-071`, `GH-072`;
- Chromium / Playwright launch and failure triage: [mandatory operational route](#chromium-ci-operational-route);
- merge, post-merge verification, cleanup: `GH-024`–`GH-030`, `GH-064`;
- issue, PR completion and unattended monitoring: `GH-063`–`GH-065`;
- repository/secret hygiene: `GH-031`–`GH-033`;
- testing package: `GH-034`–`GH-038`, `GH-060`–`GH-061`;
- full release: `GH-039`–`GH-048`;
- release-trigger behavior: `GH-049`–`GH-052`;
- documentation/process synchronization: `GH-053`–`GH-059`.

## GitHub access and preflight

GH-001. **Use the connected GitHub connector first, minimising API operations.** For supported reads/writes prefer its exact-ref or batch Git-tree capabilities to per-file calls. Fallback only for a proven unavailable qualified operation, never to circumvent permission/branch protection or create a credential.

GH-002. **A fallback transport is narrow and evidence-based.** Use it only when the GitHub plugin is responding but one exact required operation or permission is confirmed missing, or when a necessary read-only bulk operation is not exposed. Do not replace the connector as the normal workflow.

GH-003. **If required authoritative GitHub state cannot be read safely, stop mutation.** Do not guess branch heads, PR heads, release identity, CI state, or permissions.

GH-004. **Pin the exact `main` SHA before mutation.** The task branch base and broad investigation references are tied to an explicit current commit, not an assumed moving branch.

GH-005. **Read current package identity before a delivery.** Resolve `VERSION` and `PLUGIN_REVISION` and apply `DEV-027`–`DEV-040`; never infer candidate identity from a stale title, tag, README, or previous chat.

GH-006. **Complete the scoped, risk-based authority preflight before GitHub mutation.** Apply DOC-016 and DOC-049: exact main/head identity, current START_HERE/PROJECT_STATE, relevant DEV/TEST/GH/DOC rules, current Issue/PR and specialist source. Full affected books are mandatory for version/release, protected runtime, complex migration or unknown/contested authority, **not** for an unrelated R0 docs or scoped CI edit. The existing safety stop and product revision semantics are unchanged.

GH-007. **Preflight is scope/risk based.** Always check exact `main`, candidate identity, current handoff/state, and relevant same-scope open PR state. Expand to CI runs, permissions, releases, branches, artifacts, or full tree only when scope/risk requires them.

GH-008. **Broad investigation uses one pinned recursive tree as an index when practical.** Resolve the exact SHA once and fetch only the files/objects needed from that immutable snapshot rather than repeatedly rediscovering repository structure.

GH-009. **[ОТМЕНЕНО] Owner-canon/documentation reconciliation is broad by definition.** This rule previously required inspection of every active/current-looking authority whenever owner canon was recorded. The owner cancelled it on 2026-08-14 because permanent rule IDs, explicit dependency registries, targeted reconciliation under `DOC-008`, link validation, and scope/risk-based inspection provide stronger consistency without forcing a repository-wide audit for every canon change. The ID and original meaning remain permanently reserved.

## Branch and logical-scope discipline

GH-010. **One logical engineering/source scope uses one task branch and one source PR.** Branch from the exact verified `main` SHA; unrelated work gets another scope. The bounded post-publication documentation-record PR required by `GH-060`–`GH-061` is the explicit delivery-tail exception because immutable publication facts do not exist before the source merge and publication; that tail contains no product/package change. The active PR is the integration line, not a staging archive. At each coherent Source-qualified checkpoint, fast-forward that same PR to the cumulative candidate (expected-head check, no force) and verify readback. A deliberately incomplete Draft may advance without permitting merge or public activation. A short deferral is allowed only for a named real dependency, active incompatible check, preservation or safety boundary; record the exact latest SHA, reason and next action. Do not accumulate independently qualified checkpoints outside the PR simply to avoid its legitimate checks.

The functional block in DEV-007 and DEV-017 is the default PR boundary. Linked internal edits are prepared and validated together; no separate PR per helper, checkpoint, test case or documentation note.

GH-011. **Same-root-cause corrections stay in the same PR.** A stale test, fixture, documentation contract, or CI assertion exposed by the intended change is repaired in that PR; this is the GitHub application of `DEV-017`.

GH-012. **Do not mix unrelated opportunistic cleanup into a task branch.** Preserve reviewability and causality.

GH-013. **A Ready PR is the default for complete intended work.** Use Draft only for intentionally incomplete work that must be published before it is merge-ready.

GH-014. **Every PR into `main` must introduce exactly the next revision of its actual base: same `VERSION` requires base `_N` -> PR head `_N+1`; an approved `VERSION` transition requires `_1`.** The PR title and squash subject must use the *new head candidate*, and every branch commit's title must reflect its actual contemporaneous candidate. Repeated fixups on one unmerged branch do not each consume another `main` revision; the full PR must have exactly one revision increment relative to its currently mergeable `main` base. Revalidate/rebase if `main` advances; never merge two PRs targeting the same stale `_N+1`. Earlier immutable history is never rewritten to backfill this new policy (`DEV-027`–`DEV-035`).

GH-015. **Docs/governance/tests/CI-only PRs also increment `PLUGIN_REVISION` exactly once for the resulting `main` commit.** They update the version/handoff metadata consistently, but do not by themselves require a FreeBSD package build, testing publication or a stable release. State the latest published/installed package separately from the newer source-only revision; apply `DEV-033`.

## Validation and CI failure handling

## Mandatory CI resource budget and GitHub queue protection

GH-066. **One prepared logical candidate = one atomic push/commit, not one push per file.** Before publication assemble the complete related source, tests, documentation and VERSION/PLUGIN_REVISION changes, run available quick S0 syntax/unit/rule/link checks on the final diff, verify the expected base/head and use one Git tree/commit with expected-head CAS when available. Sequential per-file create/update commits are not the standard path. A real diagnosed error may produce a new exact candidate; do not create an extra head merely for queue re-trigger, routine docs or local typos. While an exact-head CI is running, do not supersede it without a substantive reason and safe handling of old checks. The approved next source revision on main, product acceptance, protected merge, release provenance and required R1–R3 tests remain unchanged. Batch linked local repairs and regressions into a coherent functional candidate before remote publication; individual local red/green steps need not become GitHub refs or commits. Prefer the one active PR trigger for integrated evidence and a bounded existing focused Source route only where a distinct prerequisite warrants it. Required exact-head checks and the mandatory Native acceptance are not reduced; select auxiliary lanes by changed dependencies and avoid repeating unaffected PHP/GUI/Shell/Python lanes solely for every internal helper. Preserve the original Git file type/mode on every existing path when constructing a tree or replacing a blob; verify the exact candidate tree against the parent and explicitly justify any intended mode change. The fast pre-push check must reject a missing native executable bit; a passing syntax test cannot qualify incorrect Git mode.

**Исполнение GH-066:** один candidate head не должен запускать одни и те же проверки одновременно по `push` в task branch и по `pull_request` того же PR. Предпочитать локальный S0 и один PR-trigger; branch-push gate допустим только если он не дублирует PR-jobs. Исправления одной подтверждённой причины объединять до следующего checkpoint; дублирующие проверки устаревших head прекращаются через concurrency; независимые необходимые VM/jobs не отменяются только из-за параллельности. Запрет дублирования не означает последовательное исполнение разных необходимых сценариев. По [обязательному правилу параллельности](TESTING_RULES.md#mandatory-parallel-execution) все независимые готовые необходимые проверки ОБЯЗАТЕЛЬНО запускаются одновременно на свободных квалифицированных ресурсах TNAS, GitHub и допущенного Jenkins; нельзя ждать чужого результата, если он не является реальной зависимостью. Один кандидат/коммит не означает один job. Последовательность сохраняется только для реальной зависимости, включая эксклюзивный ресурс; недоступность, лимит или запрет конкретного маршрута не блокирует остальные готовые проверки. До публикации кандидата проверить не только сам тест, но и фактическую доступность его маршрута запуска: workflow/registry, событие, branch/path/job conditions, допустимый ref, необходимые права и возможность получить подтверждение. Выбор исполнителя, приоритет Jenkins для допущенных Source-проверок и переходный порядок до JEN-6.3 определяются исключительно [обязательным правилом параллельности](TESTING_RULES.md#mandatory-parallel-execution). Предпочитать существующий квалифицированный маршрут; не создавать workflow или VM только ради занятости исполнителя.

GH-067. **Изменение только `PLUGIN_REVISION` в `Makefile` НЕ является основанием для запуска дорогостоящих FreeBSD/OPNsense VM-workflows.** Обязательное увеличение ревизии сохраняется. Центральная CI обязана нормализовать *только* поле PLUGIN_REVISION и отличать его от реальных изменений сборщика, зависимостей, ABI, plist, hooks, конфигурации упаковки и production-кода. Настоящее семантическое изменение сборки требует соответствующего native package test; но запрещено включать общий `- Makefile` в path filters нескольких тяжёлых workflow ради простого _N+1. Обязательная нативная приёмка затронутого функционала и полного релиза сохраняется. Изменение только YAML-файла дорогостоящего workflow проверяется быстрой source-policy проверкой; собственный путь `.github/workflows/<имя>.yml` не должен автоматически запускать эту VM. Для проверки самого runner/workflow использовать осмысленный `workflow_dispatch` и зафиксировать результат до релиза.

**Центральная CI: обязательная маршрутизация по GH-067.** Флаг `package=true` означает необходимость квалификации изменённого текущего пакетного payload/build, но **не** является универсальным разрешением для исторических VM. Запрещено связывать published archive baseline, archived four hooks/FD9, old pkg scheduler, old ELF runtime или отдельный IPFW/IPv6 probe с `package=true` либо широким `src/`/revision-only путём. Эти jobs запускаются только по собственным явно названным изменённым тестам/политикам либо ручному `workflow_dispatch`/утверждённому S3. Изменение `.github/workflows/ci.yml` — изменение логики проверки, **не** автоматическое изменение native package payload; его квалифицирует быстрый source-policy/budget gate. Запрещено также косвенно запускать чужую native VM через `pull_request.paths: .github/workflows/ci.yml` или `release.yml` в standalone workflow. Для проверки YAML самой VM применять source-policy и осознанный `workflow_dispatch`, а не автоматическую полную сборку от изменения CI-документа. Реальная штатная сборка пакета при изменении payload, manifest, ABI, зависимостей и hooks при этом сохраняется.

GH-068. **Дублирующие проверки устаревших PR head должны автоматически прекращаться.** Каждый новый/изменённый тяжёлый native PR workflow обязан использовать отдельную concurrency-group на workflow/repository/event/PR и `cancel-in-progress` для PR. Ручные `workflow_dispatch`, защищённый `main`, testing publication и stable release должны быть изолированы от такого автосброса. Повторный запуск допускается только после выяснения реального failed/cancelled/stalled/current-head статуса; нельзя создавать пустые коммиты, запускать полную матрицу по кругу или подменять queued/skipped/cancelled статусом PASS.

<a id="chromium-ci-operational-route"></a>

**Chromium CI — обязательный эксплуатационный порядок (решение владельца 12.12.2026).** Для запуска и разбора браузерных проверок использовать существующий [P3 workflow](../.github/workflows/stage5-native-browser-wan.yml) и [историю квалификации P3](verification/P3_NATIVE_FORM_I18N.md), а не повторно изобретать маршрут. Методика и границы доказательства — в [TESTING_RULES](TESTING_RULES.md#chromium-evidence-preflight).

1. Сначала на exact candidate SHA выполнить существующие быстрые source-проверки и self-test ожиданий GUI, затем использовать уже установленный исполняемый Chromium/Chrome на GitHub Runner через `STAGE5_LOCAL_CHROMIUM` и Playwright. Проверить реальный headless запуск и синтетический клик штатным `scripts/stage5-browser-wan.py --self-test` **до** QEMU/OPNsense. Не загружать другой браузер автоматически вместо исправления квалифицированного маршрута.
2. Перед VM проверить инфраструктуру самого runner: QEMU/KVM, apt/DNS, доступность образа/пакетов. Использовать существующие bounded gates, один ограниченный resolver-repair при необходимости и проверенный официальный Ubuntu archive/security fallback с сохранением подписей; при недоступности — INFRASTRUCTURE / NOT TESTED. Не отключать проверку подписей или повторять загрузки бесконечно.
3. Использовать cache-after-prepare для проверенной подготовки гостя, чистую установку официального Mk пакета текущего SHA, существующий loopback SSH tunnel и disposable guards. Бюджет P3 job — 15 минут; не присоединять старые RUNNING package-upgrade, engine/IPFW матрицы только ради GUI. Реальные backend-проверки, необходимые конкретному сценарию, не отменять.
4. На первом отказе установить последнюю завершённую стадию, первый нарушенный predicate, exact SHA, действующий selector/ожидаемый текст и фактический HTTP/DOM контракт. Различать runner/browser/bootstrap, fixture/ожидание теста и реальный дефект продукта. Проверить прежние решения P3 и текущий обработчик до новой VM; таймаут Playwright сам по себе не доказывает неисправность Chromium. Не повторять дорогостоящий job без установленного основания и проверки исправления кратчайшим доступным способом; не менять production ради устаревшего ожидания.
5. Сохранить обязательную installed RU/EN/HTTPS приёмку и отдельные native safety gates; source/mock PASS, отказ инфраструктуры и physical acceptance не взаимозаменяемы. Не создавать дополнительные workflows/ветки и не запускать всю матрицу только из-за переноса правил.

GH-070. **Watchdog не должен создавать вторую очередь GitHub Actions.** Предпочитать событие завершения доверенной CI, оставив дедуплицированный *ежечасный* cron fallback и ручной dispatch. Без отдельного решения владельца запрещён опрос каждые 10 минут в дополнение к событийному мониторингу. Сохранить проверку текущего head, определение failure/stall/ready-but-open, dedup уведомлений и реальную проверку доставки. Watchdog не должен запускать нативные CI-матрицы или самостоятельно выполнять несогласованный merge. Быстрый PR gate обязан проверять отдельные YAML path filters и внутренние job `if:` центральной CI: запрещать пакетный fan-out к чужим историческим VM, дублирующие branch-push/PR запуски и broad Makefile/Stage0 triggers. Нарушение бюджета должно давать FAIL до дорогих VM. The existing notification-only watchdog also audits the ephemeral Source-ref budget using read-only metadata; warn on over-budget or unverified inventory without making branch deletion, a new scheduled queue, or automatic merge a watchdog capability. A warning is an actionable hygiene blocker, not a product-test failure or proof of a deletable ref.

**Owner decision 2026-12-04 — autonomous CI dispatch by default.** Do not ask the owner to perform routine GitHub or TNAS launches. Use existing qualified automatic/push, protected TNAS queue or owner-authorized cloud broker routes from the active chat; verify actual exact-source run and job IDs. If a necessary compatible route is missing, prefer a narrowly reviewed repair of the existing dispatcher rather than repeated manual clicks. Owner intervention is a last resort for an actual access/safety blocker which cannot be resolved with existing authority. No arbitrary workflow selection, arbitrary inputs, new token, widened job permissions, unattended agent, new paid service, blind replay or duplicate tests. The owner-authorized broker extension [0d738584](https://github.com/Tolian82/os-zapret2-restyle/commit/0d738584de47f60dbb0cc8d95866bddb2fa2842d) adds only fixed default-input routes `g03-setup`, `g04-config`, `g06-voice`, `g07-lifecycle`, `protected-pkg` with reason `native-caller-qualification`; existing owner sender, request-only commit, exact immutable source/ref, one POST, run identity and no-replay guards remain unchanged. Mandatory TNAS/ZFS requirements and C3-specific cloud exceptions remain unchanged. New route qualification remains OPEN until source gate and actual verified dispatch; do not relabel transport PASS as native product PASS.

**Owner decision 2026-12-02 — verified dispatch (execution of GH-068).** A Git commit, push, request issue, broker request or accepted API request is not by itself a running test. Immediately after submitting each required check, read back its exact immutable source/ref and obtain the actual GitHub workflow run ID (and check the relevant job admission) or the TNAS accepted job identity/observer; keep queued, running, terminal native verdict and cleanup as distinct states. A broker/observer SUCCESS alone is not native PASS. If no run appears, make a bounded follow-up lookup by exact source, workflow/ref/event and commit checks, cross-check the actual branch/path filters, workflow availability, permissions, queue and any dispatcher result. A filtered empty list alone is not proof of no run. Classify a missing/ambiguous launch as dispatch/infrastructure BLOCKED, retain request identity and evidence, report the specific cause or UNKNOWN, and use an already authorized qualified alternative only after duplicate risk and actual prior execution state are resolved. Never retry an ambiguous POST, create an empty commit, launch a duplicate, bypass an access/safety interlock, or call the product scenario tested just because the transport succeeded. If the route cannot be repaired within the active session, report the blocker and exact next action; continue other independently ready necessary work. No unattended worker, extra OpenAI API tokens or additional persistent service is authorized by this rule.

## Issue execution, PR completion and unattended monitoring

GH-063. **An Issue is a tracked request, not running implementation or an installed watcher.** Opening, linking or updating an Issue does not automatically assign an agent, start coding, open a PR, run CI or deploy monitoring. For an owner-authorized implementation, specify its concrete execution path and acceptance evidence and advance to a scoped branch/PR in the active work whenever possible. If blocked, state the reason explicitly and leave the Issue open. Close as completed only after implementation and verification; use a clearly reasoned non-completion disposition if applicable. Never describe an idle Issue as a stuck PR.

GH-064. **The executing developer remains accountable for the PR's terminal outcome.** A Ready PR or successful CI run is not delivery. Observe and validate all scope-required checks for the **current PR head SHA**, never treating failed, cancelled, skipped, missing, queued, stalled or old-head checks as PASS. Repair same-scope failures in the same PR; when all required checks pass, verify the actual base, next source revision, review/authorization and safety gates, then complete the authorized exact-head merge, post-merge `main` verification and temporary branch cleanup. If the PR cannot be completed or work cannot continue, report that it remains OPEN with its head SHA, precise blocker and next action instead of claiming completion. Do not bypass required checks or authorization. At every end-of-cycle checkpoint reconcile the current PR head with the latest qualified cumulative candidate, explain and actively resolve any drift, and retain an explicit OPEN next action until the functional scope is accepted. Apply the intermediate branch cleanup and documentation reconciliation before reporting the checkpoint. A green auxiliary Source branch is not a substitute for the current PR required checks.

**Complete the active-session acceptance cycle (owner decision 2026-11-25).** For each authorized logical increment, follow this mandatory order:

1. Implement the task and run the applicable local checks.
2. Publish the verified commit to GitHub.
3. Wait for the applicable CI results within the active session, checking the exact current candidate head. Do not end the work merely because CI is queued or running when continued verification is possible.
4. On FAIL, inspect the actual failed-job logs, establish and correct the cause, and repeat the applicable checks. Distinguish infrastructure failures from product defects; do not weaken acceptance gates or launch speculative reruns.
5. On PASS, complete the authorized exact-head PR merge and verify the resulting main commit and applicable post-merge checks.
6. Only after completing this cycle, deliver the final acceptance report and proceed to the next implementation stage.

While CI is running, use the available active-session time for useful preparation of the next approved stage: read its specification, trace the real production paths, and prepare the necessary implementation and verification plan. Immediately dispatch all independently ready necessary checks concurrently under [mandatory parallel execution](TESTING_RULES.md#mandatory-parallel-execution) and prepare or implement independent already-authorized work in an isolated candidate when it does not depend on the outstanding verdict; never mutate the exact candidate under qualification, interrupt its checks, create competing implementations, cross a mandatory acceptance dependency or expand the approved scope. A blocked current journey remains open and its failure evidence is retained. Before integrating parallel work, reconcile actual source/dependency/artifact identity and acceptance evidence. Avoid repetitive interim reports and unnecessary requests for the owner to say "continue". If an actual blocker, owner decision, or active-session limit prevents completion, state the exact unfinished boundary and next action explicitly; never claim acceptance, pretend to continue after the session ends, or promise unattended execution without a real authorized automation. Existing exact-head, authorization, safety and CI-budget requirements remain in force.

The authorized logical increment is the completed functional block. Before reusing a successful expensive native PR qualification, verify the resulting main tree equals the accepted head and relevant dependencies, build inputs and execution contract are unchanged. Main integrity and release classification still run. If equality or applicability cannot be established, run the affected mandatory native gate on main. Do not skip an explicit S3/release criterion or reuse old PASS for changed bytes.

GH-065. **Unattended completion alerts require a real, separately operating automation.** An Issue, GitHub Actions CI, open/idle chat or intention to follow up is not a watchdog and cannot wake an inactive assistant. A deployed GitHub-native watcher must check owner-managed open PRs against their **current head** and scope-specific required checks on relevant CI completion, with a bounded scheduled fallback; classify ready-but-open, failed, stalled and stale conditions and send deduplicated actionable notifications. Obsolete, cancelled or skipped checks never establish current-head PASS. Privileged watchers must not execute untrusted PR code, leak secrets, weaken protections or silently auto-merge. Notifications alone do not repair or merge PRs; autonomous action requires separately configured authorization and all normal safety gates. **Notification delivery is a separate qualified gate:** an attempted comment that GitHub returns HTTP 403/429, a successful read-only state classification, a passed unit test, or a red run alone is **not** proof that the owner received an alert. A privileged watcher must retain trusted-default-branch execution, deduplicated current-head scanning and a bounded scheduled fallback; it must fail visibly on comment refusal, preserve a minimal redacted API diagnostic and safe GitHub Actions summary without leaking secrets or claiming the summary is a pushed notification. Document and verify actual requested/effective token permissions and at least one live PR-timeline write, while maintaining the developer's GH-064 responsibility to finish Ready PRs.

**Implementation and reproducibility (informational, not a new rule):** [PR completion watchdog — architecture, history, and reusable installation](GITHUB_PR_COMPLETION_WATCHDOG.md) is the single portable implementation guide for GH-065. [Repository-specific operational runbook](verification/github-pr-completion-watchdog.md) records our current deployment, examples and monitoring evidence. This distinction preserves GH-063–GH-065 as the only normative policy.

## PR merge and post-merge verification

GH-024. **Merge only the exact verified PR head.** Use expected-head protection when available so a moved head cannot be merged accidentally.

GH-025. **Normal project integration is one squash merge per logical scope.** The resulting `main` subject uses the exact candidate prefix and describes the logical change.

GH-026. **Verify the resulting `main` after merge.** Confirm the new SHA and applicable main-integrity/release-classification behavior rather than assuming PR checks automatically prove post-merge state.

GH-027. **Published release identity and bytes are forward-only.** Never force-update `main`, move a published tag to another commit, replace already-published package/checksum assets under the same release identity, or hide a failed publication by rewriting history. Repair substantive publication errors forward. Human-facing release notes may be transparently corrected when that edit does not change the release identity, tag target, binary/checksum assets, or conceal a publication defect.

GH-028. **Temporary branches are completion machinery, not permanent clutter.** After merge/completion, preserve useful unique work first; otherwise delete the temporary task/publication branch and verify normal branch state. For ephemeral Source-CI refs, completion means the exact required runs and dependent consumers are terminal, and the complete unique commit history is reachable from a verified durable integration or archive ref. Clean these refs at intermediate checkpoints; do not wait for final merge. Check the exact ref/SHA, ancestry or explicit verified archival preservation, all relevant run/consumer and open PR head/base dependencies, and re-read the ref before deletion; use an expected-SHA deletion lease where available. Never delete an unverified, moved, protected or still-needed ref, or mistake matching file contents after squash for preservation of unique history. A failed terminal test is still failed evidence, not a reason to discard unique work. Verify absence after deletion; when authority or tooling is missing record cleanup OPEN and the specific unblocking route.

GH-029. **Routine branch cleanup needs no separate owner confirmation.** Apply `CHAT-010` and `CHAT-022`; escalate only a real permission, tooling, or safety boundary.

GH-030. **Normal steady-state branch hygiene is `main` plus explicitly retained long-lived recovery/work branches.** Do not leave obsolete task/publication branches after safe integration. Normal in-flight budget per logical scope: one integration PR branch plus at most two ephemeral Source refs (current and, only when needed, previous). The budget is an operational creation/closure gate, not permission to delete unpreserved history. Before creating another ref, reconcile existing refs and retire safely eligible ones; a documented active dependency or preservation/permission blocker is the only temporary exception. Prefer the existing single PR or qualified non-ref dispatch route over per-edit Source branches. Keep other protected work, recovery and release refs outside this budget and unchanged. Do not create another Source ref solely because cleanup is blocked.

## Repository artifact and secret hygiene

GH-031. **Do not commit transport, scratch, or backup artifacts.** `.orig`, `.rej`, `.patch`, `.diff`, `.b64`, `.base64`, `.bak`, split parts, editor backups, and equivalent temporary files are not repository state unless an explicitly approved artifact format requires them.

GH-032. **Never publish secrets or sensitive private configuration.** Credentials, tokens, private configuration, private exploit details, or unredacted sensitive logs do not belong in public issues, PRs, commits, release assets, or repository documentation.

GH-033. **Repository hygiene checks are part of normal CI.** Do not disable or weaken them merely to make an incorrect tree pass.

## Owner testing-package publication

GH-034. **Interpret owner package shorthand through `CHAT-015`, `CHAT-016`, and `CHAT-027`.** A testing package is persistent GitHub delivery, not an ephemeral Actions artifact unless the owner explicitly requests build evidence only.

GH-035. **Every published testing `.pkg` is tied to the exact immutable merged `main` source commit that first introduced its version/revision identity.** Verify ancestor status, distinct parent candidate, exact candidate version/revision, tag target, uploaded package identity and digest. Later `main` commits have *new* revision identities under `DEV-032`, even when they changed only docs, and therefore never silently replace or relabel an earlier published package. A source-only revision is not automatically a published `.pkg`; an explicitly requested package must be built and published from its exact candidate commit through `GH-060`–`GH-061`.

GH-036. **Testing-package publication does not promote the stable project package repository.** No stable Pages/pkg-repository update or full-release claim occurs merely because a `.pkg` is published for testing.

GH-037. **Testing package bytes remain retrievable after workflow completion.** Use a persistent GitHub release/prerelease asset or equivalent approved persistent GitHub surface; Actions artifacts, local files, sandbox files, and chat attachments are build evidence or transport artifacts, not package delivery.

GH-038. **Temporary testing-publication branches are removed after successful immutable publication once unique work is safely preserved.** Do not leave version-specific publisher branches as permanent process state. The publisher must execute the exact ref cleanup even when subsequent Draft publication-record PR creation fails for GitHub token permissions, **but only after independently verifying the native `.pkg` asset and immutable tag/target**. A failed PR-creation step remains a failed run and requires a separately completed GH-061 documentation record; cleanup must never mask that failure or delete the publisher head before release verification. Do not cleanup after cancellation or failed/unverified package publication. Retire obsolete publisher branches by verifying their exact immutable tags, published `.pkg` assets and source SHA; preserve unique unmerged histories in the dedicated archive first.

GH-060. **An owner package/patch command is complete only after direct persistent GitHub delivery of the native OPNsense `.pkg`; external shell installers are forbidden (owner decision 10.11.2026).** An intermediate testing package is qualified and published before outstanding owner-live acceptance rows are exercised on that package; those rows must remain OPEN and must not be misreported as PASS. Require affected safety, package ABI/manifest and native artifact evidence before publication, not unrelated historical full-product test matrices. Follow `DEV-040`, `CHAT-015`–`CHAT-016`, `CHAT-027`, exact-head merge and native package qualification; when a new candidate is explicitly requested, publish its exact candidate-defining merged source commit using the generic testing publisher without requiring a second approval. Publish **only** `os-zapret2-restyle-<actual-version>.pkg` as the new testing installation asset and verify its immutable tag/target, SHA-256, manifest ABI and GitHub URL, plus `GH-061` publication record/cleanup and `DOC-037` documentation reconciliation. No SH companion installer is generated, uploaded, offered or executed; old immutable release assets are historical and not rewritten. The owner-facing result includes the verified direct `.pkg` link and three native shell lines **containing no SH installer**: `fetch -o /root/os-zapret2-restyle-<actual-version>.pkg <direct-pkg-asset-URL>`, `pkg add -f /root/os-zapret2-restyle-<actual-version>.pkg`, `pkg info -x os-zapret2-restyle`. A local `pkg add -f` does not fetch unavailable dependencies: first resolve **only actual manifest-declared missing/outdated dependencies** through interactive official `pkg install -r OPNsense`, reviewing all proposed changes, without automatic hidden modifications, `pkg add -M`, stock FreeBSD repos or omitted pkg hooks. The known native `pkg install -f /path/to/archive.pkg` solver segmentation fault is not the replacement route. Neither source PR, Actions artifact nor sandbox archive completes package delivery. If blocked, report it directly. Stable Pages/pkg repository remains unchanged for testing candidates.

GH-061. **Successful pkg-only testing publication creates a bounded Draft publication-record PR; that PR is part of completion.** The generic publisher creates a branch from the current `main` and one evidence record under `docs/verification/evidence/testing-publications/` with immutable candidate/source SHA/tag, **only the `.pkg` asset and its SHA-256**, manifest ABI, publisher workflow and direct pkg URL/commands. Do **not** generate or require installer-asset/SHA fields for future publications; historical previously recorded SH assets remain unchanged facts of prior immutable releases. The assistant reconciles bounded current docs, increments `PLUGIN_REVISION` exactly once for the docs-only merge under `DEV-032`–`DEV-033` without publishing another package, requires exact-head docs/governance CI, merges, verifies `main` and cleans temporary branches. The publication-record PR must not modify product/runtime, builder, workflow, scripts, repository output or binaries; only `Makefile` revision increment is permitted beyond documentation. Documentation ownership follows `DOC-037`.

GH-039. **Interpret `релиз` through `CHAT-017` and `DEV-039`.** A full release is not complete until the package repository/Web-install boundary is verified.

GH-040. **A full release requires explicit owner release authority.** Do not infer a stable release merely because CI is green or a package exists.

GH-041. **A full release uses the exact current candidate.** It may publish the current `_N`; publication itself does not reset revision under `DEV-038`.

GH-042. **A full release must pass the README gate.** Apply `DOC-038`–`DOC-039` before release preparation.

GH-043. **Release-preparation merge identity is explicit.** The verified merge subject is `v<VERSION>_<PLUGIN_REVISION>: Prepare release v<VERSION>` with only repository-accepted squash suffix variation.

GH-044. **The semantic release tag is immutable and points to the exact release-preparation merge.** If `v<VERSION>` already exists at another commit, do not move it; use a new owner-approved project version for a later release.

GH-045. **A full GitHub Release contains the exact package and checksum assets and is not a testing prerelease.** Verify released asset identity against the source candidate.

GH-046. **A full release publishes and verifies the matching `FreeBSD:15:amd64` project package repository.** Confirm generated repository metadata, package location, and OPNsense Web install/update availability.

GH-047. **A second-component transition is guarded by `DEV-036`–`DEV-037`.** It starts at `_1`, includes explicit full-release preparation, and performs the documentation-line rollover in `DOC-028`–`DOC-030`.

GH-048. **A third-component transition is guarded by `DEV-034`–`DEV-035`.** It starts at `_1` but does not trigger a full release unless the same exact merge is explicitly release preparation.

## Release-trigger behavior

GH-049. **Every new `main` commit is version-validated and release-classified:** same-`VERSION` commits must increment `_N` exactly once, and valid `VERSION` transitions start at `_1`; only the exact explicit release-preparation subject triggers a full release. An ordinary `main` revision increment does **not** publish a tag, package or stable release. Enforce both the base-to-PR-head gate and the actual parent-to-merged-`main` gate; rejected/stale revisions must be corrected before integration.

GH-050. **A third-component-only `VERSION` change requires `_1` and is accepted as a development-stage transition without release by default.** Release occurs only with explicit release-preparation identity.

GH-051. **A first/second-component transition requires `_1` and explicit full-release preparation.** A second-component transition without owner authority under `DEV-036`–`DEV-037` is a failed governance boundary, not an implicit release.

GH-052. **An explicit release-preparation merge at the current candidate creates or verifies the semantic tag and dispatches the full release workflow.** Post-release verification remains mandatory.

## Documentation and process synchronization

GH-053. **Every GitHub delivery applies documentation reconciliation.** Apply `DOC-036`, `DOC-037`, and `DOC-047`. Facts/contracts/handoff/plan/rules known before source merge are reconciled in that logical source PR. Facts that exist only after successful immutable testing-package publication—such as release/tag identity, asset digest, publication workflow result, and automatic publisher-branch cleanup—are reconciled immediately in the bounded docs-only publication-record PR required by `GH-060`–`GH-061`; this is the explicit post-publication exception to the same-source-PR rule and must contain no product/package change. Otherwise use an evidence-based no-op when nothing documented changed.

GH-054. **Touch bounded documents only when their role requires it.** Apply `DOC-011`, `DOC-012`, and `DOC-047`; do not mechanically edit state, handoff, roadmap, or rule books merely to increase PR file count.

GH-055. **GitHub-rule changes are recorded in their canonical home first.** Add or amend the persistent `GH-*` rule here or in TESTING_RULES.md for verification and CI test selection, then reconcile affected references and checks under `DOC-008` and `DOC-042`–`DOC-045` in the same logical scope.

GH-056. **Legacy GitHub decisions are rationale/history, not competing current procedure.** Where an older decision was superseded, preserve it as history and do not merge obsolete behavior back into this file.

GH-057. **The repository tree must be self-consistent at merge.** Active canonical paths, navigation, current state/handoff, rule references, tests, and local documentation links must resolve together; known dangling or contradictory current references block merge under `DOC-019`, `DOC-045`, `DOC-047`, and `DOC-053`.

GH-058. **A canonical rule-book change must pass cross-reference integrity validation.** The bidirectional registries, active rule-body references, and rule lifecycle state must agree under `DOC-042`–`DOC-045` before merge.

GH-059. **Deleting or renaming documentation is a repository-wide reference migration.** Apply `DOC-053`: migrate affected tracked Markdown links and active navigation in the same logical scope, then require the internal-link validator to pass. Do not keep an obsolete duplicate document merely to preserve an in-repository link when those references can be migrated cleanly.

## Cross-reference registry

### Outbound references

<!-- RULE-XREF-OUT-BEGIN -->
| Source rule | Target rules |
|---|---|
| `GH-005` | `DEV-027`, `DEV-028`, `DEV-029`, `DEV-030`, `DEV-031`, `DEV-032`, `DEV-033`, `DEV-034`, `DEV-035`, `DEV-036`, `DEV-037`, `DEV-038`, `DEV-039`, `DEV-040` |
| `GH-006` | `DOC-016`, `DOC-049` |
| `GH-010` | `DEV-007`, `DEV-017` |
| `GH-011` | `DEV-017` |
| `GH-014` | `DEV-027`, `DEV-028`, `DEV-029`, `DEV-030`, `DEV-031`, `DEV-032`, `DEV-033`, `DEV-034`, `DEV-035` |
| `GH-015` | `DEV-033` |
| `GH-029` | `CHAT-010`, `CHAT-022` |
| `GH-034` | `CHAT-015`, `CHAT-016`, `CHAT-027` |
| `GH-035` | `DEV-032` |
| `GH-039` | `CHAT-017`, `DEV-039` |
| `GH-041` | `DEV-038` |
| `GH-042` | `DOC-038`, `DOC-039` |
| `GH-047` | `DEV-036`, `DEV-037`, `DOC-028`, `DOC-029`, `DOC-030` |
| `GH-048` | `DEV-034`, `DEV-035` |
| `GH-051` | `DEV-036`, `DEV-037` |
| `GH-053` | `DOC-036`, `DOC-037`, `DOC-047` |
| `GH-054` | `DOC-011`, `DOC-012`, `DOC-047` |
| `GH-055` | `DOC-008`, `DOC-042`, `DOC-043`, `DOC-044`, `DOC-045` |
| `GH-057` | `DOC-019`, `DOC-045`, `DOC-047`, `DOC-053` |
| `GH-058` | `DOC-042`, `DOC-043`, `DOC-044`, `DOC-045` |
| `GH-059` | `DOC-053` |
| `GH-060` | `CHAT-015`, `CHAT-016`, `CHAT-027`, `DEV-040`, `DOC-037` |
| `GH-061` | `DEV-032`, `DEV-033`, `DOC-037` |
<!-- RULE-XREF-OUT-END -->

### Inbound references

<!-- RULE-XREF-IN-BEGIN -->
| Target rule | Referenced by |
|---|---|
| `GH-004` | `CHAT-012`, `DOC-049` |
| `GH-006` | `DOC-016` |
| `GH-010` | `CHAT-010`, `DEV-007` |
| `GH-011` | `CHAT-010`, `DEV-017` |
| `GH-012` | `CHAT-010` |
| `GH-013` | `CHAT-010` |
| `GH-014` | `CHAT-010`, `DEV-033` |
| `GH-015` | `CHAT-010`, `DEV-033` |
| `GH-024` | `CHAT-010`, `CHAT-018` |
| `GH-025` | `CHAT-010`, `CHAT-018` |
| `GH-026` | `CHAT-010`, `CHAT-018`, `DOC-049`, `GH-069` |
| `GH-027` | `CHAT-010`, `CHAT-018` |
| `GH-028` | `CHAT-010`, `CHAT-018` |
| `GH-029` | `CHAT-010`, `CHAT-018` |
| `GH-030` | `CHAT-010`, `CHAT-018` |
| `GH-034` | `CHAT-015`, `CHAT-016`, `CHAT-027`, `DEV-040` |
| `GH-035` | `CHAT-015`, `CHAT-016`, `CHAT-027`, `DEV-040` |
| `GH-036` | `CHAT-015`, `CHAT-016`, `CHAT-027`, `DEV-040` |
| `GH-037` | `CHAT-015`, `CHAT-016`, `CHAT-027`, `DEV-040` |
| `GH-038` | `CHAT-015`, `CHAT-016`, `CHAT-027`, `DEV-040` |
| `GH-039` | `CHAT-017`, `DEV-039`, `DOC-038` |
| `GH-040` | `CHAT-017`, `DOC-038` |
| `GH-041` | `CHAT-017`, `DEV-038`, `DOC-038` |
| `GH-042` | `CHAT-017`, `DOC-038` |
| `GH-043` | `CHAT-017`, `DOC-038` |
| `GH-044` | `CHAT-017`, `DOC-038` |
| `GH-045` | `CHAT-017`, `DEV-039`, `DOC-038` |
| `GH-046` | `CHAT-017`, `DEV-039`, `DOC-038` |
| `GH-047` | `CHAT-017`, `DEV-036`, `DEV-037` |
| `GH-048` | `CHAT-017` |
| `GH-049` | `CHAT-017`, `DEV-033` |
| `GH-050` | `CHAT-017` |
| `GH-051` | `CHAT-017`, `DEV-036`, `DEV-037` |
| `GH-052` | `CHAT-017` |
| `GH-053` | `DOC-037`, `DOC-047` |
| `GH-054` | `DOC-047` |
| `GH-060` | `CHAT-015`, `CHAT-016`, `CHAT-027`, `DEV-040`, `DOC-037`, `DOC-047` |
| `GH-061` | `CHAT-015`, `CHAT-016`, `CHAT-027`, `DEV-040`, `DOC-037`, `DOC-047` |
| `GH-064` | `GH-069` |
| `GH-068` | `DEV-061` |
| `GH-070` | `GH-072` |
<!-- RULE-XREF-IN-END -->

## Rule lifecycle

- `GH-009` — **ОТМЕНЕНО**, 2026-08-14; no replacement.

Cancelled/replaced IDs remain physically in this file and are never recycled.
