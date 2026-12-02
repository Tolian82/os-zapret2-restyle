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
