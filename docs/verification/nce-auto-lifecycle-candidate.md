# NCE-2A ordinary Auto lifecycle — isolated source candidate

Control issue #53. Base 1286864ab5a0bc242448adfb735acb58268c697e. No registry entry, no native admission,
no workflow change, no guest execution. New --native-reusable-auto is
candidate-only, bound to existing dedicated guest executor context; it
must not be invoked manually. Existing legacy build/install compatibility
flags remain intact and are not new permission to use disposable actions.

First group shares original G04/G03 cold bootstrap and first Auto Apply,
extracts NO_CHANGE and STOPPED unchanged Auto Apply checks unchanged
into helpers also called by the existing cloud paths, then uses ordinary
Stop/Start, linked Apply START, ordinary Restart, final Stop. No Lab,
fault overlay, forced process termination, assigned OPT, scheduled
restart test or actual reboot. Existing C3 branch unchanged; full cloud
oracles preserved, distinct limited PASS_NCE_AUTO_ORDINARY_LIFECYCLE.

Additional guard is a read-only context consistency check (fixed
existing root/private job chain, canonical matching pending/request,
arm, result absence, exact Git HEAD, KVM, ZFS), not independent
authentication or acquisition/attestation of the executor lock.
The executor remains responsible for authorization, serialization,
CLEAN and final STOPPED/package/runtime/registry evidence. No arbitrary
paths or commands from request. Scope also compares foreign Config
projection (excluding plugin subtree and stock revision metadata) and
foreign IPFW from post-install before first Apply to final Stop.
G04 preserves original non-plugin Config across installation by its
existing firmware registration oracle. Independent purge and CLEAN
required separately; no catch-and-clean on failure.

Source-only verification pending actual Python execution. Added AST
focused test; source transformation checked against exact original
blocks. Do not register until source tests, common bootstrap side
effect review (including cron/cache), guard/refusal and timeout review
are complete. Need actual FreeBSD TNAS qualification only after NCE-3.
Future changed Apply preference/scheduler and All/List not covered.

## NCE-2B — refreshed source and focused execution

Preserve active product 215d31324681f7f1a3d2257f5452ad1de030dbec
seal-import correction exactly; merge into isolated branch only. New
ordinary scope uses full Normal IPFW range 19000–19099 for independent
census, preserves other rules, verifies initial first Apply receipt and
scheduler remains off. Add executable synthetic binding refusals and
host refusal checks. The existing G04 foreign rule helper's narrower
range is retained in original oracles, not used as the new independent
census. The comparison starts after shared install/setup; the original
G04 registration oracle protects foreign Config across installation.
Shared bootstrap uses original package hooks, original public configd
setup, scoped release cache under /var/db/zapret2-restyle; this is the
already exercised C3 bootstrap, not new host installation logic.
Review of exact cleanup scope and actual guest run remain pending.

Local checkout blocked by DNS. The branch-only one-shot source workflow
runs existing harness self-test and focused tests, no guest or native
job, no registry changes. Workflow is qualification-only; exclude it
from product promotion. Synthetic test metadata is not host attestation.

## NCE-2 source qualification / NCE-3 isolated registry candidate (2026-12-02)

Original isolated run 46940415784 failed before job creation: YAML plain
scalar contained colon-space in commit message. Reproduced local PyYAML
ScannerError, corrected to folded scalar; no harness or test changes.
Exact corrected workflow blob 65fddcf825f30571f3a40be4527d0cf0d3998699:
local BaseLoader structural assertions and bash -n PASS, remote blob
identical. Actual [run 46940953787](https://github.com/Tolian82/os-zapret2-restyle/actions/runs/46940953787),
exact e81bcdfe73582e23304733d2d31ae6d0738f8bf8, job 143675026988 SUCCESS,
original log: contents/metadata read, 14/14 focused tests (0.413 s), original
TZ6V4_SCHEMA3_NATIVE_SOURCE=PASS. Source scope GO, not FreeBSD/native GO.

Added isolated s13-auto-lifecycle registry entry only; old entries
unchanged. TNAS/ZFS only, original shared bootstrap compatibility flags
(no C3-only diagnostic flag), original executor's 1100-second maximum,
six exact markers, ten boolean fields and four generation IDs. Exact
entrypoint, receipt fields and marker strings reviewed against unchanged
harness and deployed executor source; registry checks here are static
shape/oracle consistency, not executed executor validation. 1100 seconds
is an enforced upper bound, not a measured runtime; native time budget
and behavior still need qualification. Do not extend timeout, bypass
guards, or retry on refusal.

Shared release cache lives within product-owned /var/db/zapret2-restyle;
ordinary path adds no custom OPT/network fixture or injected installed
code. Package provides its existing cron file and ordinary scheduler
remains off; stock minute collector may still run while active. Actual
native stability and removal of package-owned cron/cache on purge not
measured here. Source review of original package/registration/purge is
not proof of native cleanup. Preserve exact pinned purge, independent
CLEAN, and inspect required cleanup evidence in NCE-4; do not broaden
purge. No automatic native job, approved-ref update or worker changes.
Qualification-only workflow must be excluded from product promotion.
NCE-3 actual executor validation/admission review OPEN; NCE-4 OPEN.

## NCE-3 parser qualification and integration snapshot — cycle 5

Local Python 3.13.5 executed the exact extracted registry_entry and
native_receipt functions and supporting require/trusted/checked_json/
suite helpers from control main fbd0dd391e12103055397255283649a8a1e3f861.
Excerpt consistency FNV-1a 0f967629; protocol match/constants and
unique-object handling reproduced from original source. Exact product
registry bytes reconstructed and Git blob verified:
cad424d9941e8fdd74d264e07f842e31da0348ce. Real temporary Git index,
non-executed tracked entrypoint fixture, bounded local git ls-files
seam; no real checkout of protected source, guest or executor main.

18/18 executable checks PASS: NCE entry and digest, existing C3,
cloud-only All/List and unknown refusal, disposable/reboot/timeout/
RUNNING/reserved environment refusal; synthetic complete receipt,
missing/duplicate marker, wrong source/status, int instead of bool,
invalid generation, duplicate/absent terminal record. This proves
portable parser/evidence compatibility, not real native PASS. Prior
14/14 source and original self-test evidence remains limited to
unchanged harness/test blobs.

Integration snapshot from exact active 215d31324681f7f1a3d2257f5452ad1de030dbec; includes only harness,
registry, focused test and docs. Isolated qualification workflow not
included in tree. Do not promote or admit: concurrent S13 focused
Auto NO_CHANGE job #54 is bound to protected
9b2e31fb305ce19b4655075b92b33c4dbccdbdad. Its additional daily-preference route and
registry are absent from this snapshot; must reconcile their exact
result and source/ancestry before future protected fast-forward.
No changes to active or protected refs, control main, queue or guest.
NCE-3 portable contract GO; promotion and NCE-4 native gate OPEN.

## NCE integration — concurrent focused route retained

Combined isolated candidate with protected focused-route ancestor
9b2e31fb305ce19b4655075b92b33c4dbccdbdad. Retain exact original focused terminal branch and registry
entry (daily preference), share unchanged strict NO_CHANGE image
oracle, returning nc_after to its original Config identity check.
NCE reusable route remains scheduler Off. Conflicting modes refuse
before setup. Existing C3, All/List, full cloud physical and protected
source routing preserved; no production payload or workflow changes.
This is isolated source reconciliation, NOT result of #54 and NOT
permission to move ci/tnas-approved. #54 still open without canonical
receipt at reconciliation. No rerun or purge; its coordinating task owns
the result/cleanup. Combined exact-source tests remain OPEN pending a
bounded source-only run. No native admission.

## NCE cycle 9 — actual combined source GO and refreshed admission snapshot

Actual GitHub Actions [46948106745](https://github.com/Tolian82/os-zapret2-restyle/actions/runs/46948106745)
completed SUCCESS, exact qualification SHA 848384328c36dff9dc9139d3f2ac90ef52e6924f, job 143701820491.
Original job log confirms exact checkout, Contents/Metadata read, 15/15
focused tests (0.431s) and TZ6V4_SCHEMA3_NATIVE_SOURCE=PASS.
Harness, registry and focused test blobs/modes identical to e4af7de5.
No new native result for ordinary Auto. Temporary source workflow excluded.

Owner-approved current product base 64261f1c12bf755eda8ff4a05e23354c210b9840 changes only five
planning/routing docs since 215d3132. Preserve those exact blobs. Merge
ancestry includes protected 9b2e31fb305ce19b4655075b92b33c4dbccdbdad and current active base; no changes
to production source, existing workflows or deployed executor. Admission
snapshot remains isolated; do not move protected ref without current
queue/readiness confirmation. #54 canonical PASS/STOPPED for narrow
daily-preference ZFS NO_CHANGE is external evidence, not NCE full
ordinary scheduler-Off qualification or CLEAN. #54 still open at
review; separate purge and independent status/CLEAN belong to product
coordination. Do not duplicate or bypass. When available, verify current
protected and active heads, latest canonical CLEAN, queue, and native
admission policy; submit one typed s13-auto-lifecycle job with exact
approved source. After PASS/STOPPED require separate scoped purge and
independent CLEAN, on failure retain evidence and halt per protocol.
No additional source execution needed for documentation-only merge
if exact qualified code/registry/test blobs and runtime baseline
remain identical; no native gate waived. NCE-4 remains OPEN.
