#!/bin/sh

set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
CONTROLLER="${CONTROLLER:-${ROOT_DIR}/src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api/ServiceController.php}"
VIEW="${VIEW:-${ROOT_DIR}/src/opnsense/mvc/app/views/OPNsense/Zapret/general.volt}"
LAUNCHER="${LAUNCHER:-${ROOT_DIR}/src/opnsense/scripts/OPNsense/Zapret/setup_launcher.sh}"
TRANSACTION="${TRANSACTION:-${ROOT_DIR}/src/opnsense/scripts/OPNsense/Zapret/setup_transaction.sh}"
ACTIONS="${ACTIONS:-${ROOT_DIR}/src/opnsense/service/conf/actions.d/actions_zapret.conf}"
TMP_ROOT=$(mktemp -d "${TMPDIR:-/tmp}/zapret-gui-runtime-test.XXXXXX")
trap 'rm -rf "${TMP_ROOT}"' EXIT INT TERM HUP

fail()
{
    echo "FAIL: $*" >&2
    exit 1
}

SERVICE_MOCK="${TMP_ROOT}/service"
SERVICE_CALLS="${TMP_ROOT}/service.calls"
GIT_MOCK="${TMP_ROOT}/git"
ZAPRET_DIR="${TMP_ROOT}/zapret2"
DVTWS_BIN="${ZAPRET_DIR}/binaries/my/dvtws2"
STATE_DIR="${TMP_ROOT}/state"
RUN_DIR="${TMP_ROOT}/run"
ACTIVE_RELEASE_FILE="${STATE_DIR}/runtime.release"

mkdir -p "${ZAPRET_DIR}/.git" "${STATE_DIR}" "${RUN_DIR}"
printf '%s\n' ready > "${STATE_DIR}/setup.status"

cat > "${SERVICE_MOCK}" <<'MOCK'
#!/bin/sh
printf '%s\n' "$*" >> "${SERVICE_CALLS_FILE}"
exit "${SERVICE_RESULT:-0}"
MOCK
chmod +x "${SERVICE_MOCK}"

cat > "${GIT_MOCK}" <<'MOCK'
#!/bin/sh
printf '%s\n' "${GIT_RELEASE:-v1.0.4}"
MOCK
chmod +x "${GIT_MOCK}"

runtime_status()
{
    SERVICE_CALLS_FILE="${SERVICE_CALLS}" \
    SERVICE_RESULT="${1}" \
    GIT_RELEASE=v1.0.4 \
    SERVICE_SCRIPT="${SERVICE_MOCK}" \
    GIT_BIN="${GIT_MOCK}" \
    ZAPRET_DIR="${ZAPRET_DIR}" \
    DVTWS_BIN="${DVTWS_BIN}" \
    STATE_DIR="${STATE_DIR}" \
    ACTIVE_RELEASE_FILE="${ACTIVE_RELEASE_FILE}" \
    RUN_DIR="${RUN_DIR}" \
    "${LAUNCHER}" status
}

rm -f "${DVTWS_BIN}" "${SERVICE_CALLS}" "${ACTIVE_RELEASE_FILE}"
STATUS_OUTPUT=$(runtime_status 0)
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx 'installed=0' || fail "missing runtime was not reported"
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx 'service=error' || fail "missing runtime did not report Error"
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx 'version=' || fail "missing runtime reported a version"
[ ! -e "${SERVICE_CALLS}" ] || fail "service status was queried without dvtws2"

mkdir -p "$(dirname "${DVTWS_BIN}")"
: > "${DVTWS_BIN}"
chmod +x "${DVTWS_BIN}"
STATUS_OUTPUT=$(runtime_status 0)
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx 'installed=1' || fail "installed runtime was not reported"
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx 'service=started' || fail "running dvtws2 was not reported"
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx 'version=v1.0.4' || fail "exact runtime tag was not reported"
STATUS_OUTPUT=$(runtime_status 1)
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx 'service=stopped' || fail "stopped dvtws2 was not reported"

# During a transaction the committed active marker must remain authoritative even
# after setup.sh has already moved the Git checkout to the selected candidate.
printf '%s\n' v1.0.3 > "${ACTIVE_RELEASE_FILE}"
STATUS_OUTPUT=$(runtime_status 0)
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx 'version=v1.0.3' ||
    fail "active release marker did not override transient Git HEAD"

# During setup the daemon owns native FD9: passive runtime status must
# report busy without recursively invoking the locked native status command.
rm -f "${SERVICE_CALLS}"
sleep 30 >/dev/null 2>&1 &
setup_mock_pid=$!
printf '%s\n' "${setup_mock_pid}" > "${RUN_DIR}/setup.pid"
STATUS_OUTPUT=$(runtime_status 0)
kill "${setup_mock_pid}" 2>/dev/null || true
wait "${setup_mock_pid}" 2>/dev/null || true
rm -f "${RUN_DIR}/setup.pid"
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx 'busy=1' ||
    fail "running setup daemon not recognized as busy"
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx 'setup=installing' ||
    fail "busy setup was not rendered as installing"
[ ! -e "${SERVICE_CALLS}" ] ||
    fail "passive busy status called native service under its held FD9"

# Exact last first-install cause, not an arbitrary or intermediate record.
rm -f "${DVTWS_BIN}" "${ACTIVE_RELEASE_FILE}"
printf '%s\n' failed 'cause=release-list-unavailable' > "${STATE_DIR}/setup.status"
STATUS_OUTPUT=$(runtime_status 0)
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx 'lastsetupfailure=release-list-unavailable' ||
    fail "qualified last setup cause lost"
OPERATION=2983ba1c2983ba1c2983ba1c2983ba1c
printf '%s\n' failed 'cause=release-list-unavailable' "operation=${OPERATION}" > "${STATE_DIR}/setup.status"
STATUS_OUTPUT=$(runtime_status 0)
printf '%s\n' "${STATUS_OUTPUT}" | grep -Fqx "lastsetupoperation=${OPERATION}" ||
    fail "qualified operation ID missing"
printf '%s\n' failed 'cause=release-list-unavailable' 'operation=invalid' > "${STATE_DIR}/setup.status"
STATUS_OUTPUT=$(runtime_status 0)
if printf '%s\n' "${STATUS_OUTPUT}" | grep -q '^lastsetup'; then
    fail "malformed setup operation reflected"
fi
printf '%s\n' failed 'cause=release-list-unavailable' extra > "${STATE_DIR}/setup.status"
STATUS_OUTPUT=$(runtime_status 0)
if printf '%s\n' "${STATUS_OUTPUT}" | grep -q '^lastsetupfailure='; then
    fail "malformed setup cause reflected"
fi
printf '%s\n' installing 'cause=release-list-unavailable' > "${STATE_DIR}/setup.status"
STATUS_OUTPUT=$(runtime_status 0)
if printf '%s\n' "${STATUS_OUTPUT}" | grep -q '^lastsetupfailure='; then
    fail "intermediate setup cause exposed"
fi

# One configd placeholder receives one selected version; setup_launcher already supplies install.
grep -Fq '[setup_install]' "${ACTIONS}" || fail "dedicated selected-release action is missing"
grep -Fq 'setup_launcher.sh install' "${ACTIONS}" || fail "selected-release action does not supply install mode"
[ "$(awk '/^\[setup_install\]$/{inside=1;next} /^\[/{inside=0} inside && /^parameters:/{print}' "${ACTIONS}")" = 'parameters:%s' ] ||
    fail "selected-release action must accept exactly one parameter"
if grep -Fq '[setup]' "${ACTIONS}"; then
    fail "ambiguous two-part setup action remains"
fi

grep -Fq 'configdpRun(' "${CONTROLLER}" || fail "parameterized configd launch is missing"
grep -Fq "'zapret setup_install_verified'" "${CONTROLLER}" || fail "correlated selected-release action is not used"
grep -Fq '[$version, $operation]' "${CONTROLLER}" || fail "selected release and operation were not passed"
[ "$(awk '/^\[setup_install_verified\]$/{inside=1;next} /^\[/{inside=0} inside && /^parameters:/{print}' "${ACTIONS}")" = 'parameters:%s %s' ] ||
    fail "correlated action must accept exactly two parameters"
grep -Fq 'false,' "${CONTROLLER}" || fail "launcher acceptance is not read synchronously"
grep -Fq "\$response !== 'OK'" "${CONTROLLER}" || fail "launcher acceptance does not require exact OK"
# Limit the historical setup contract check to the upstream release handler.
# Additional Resources now legitimately returns its own per-click operation ID.
if grep -Fq "['install', \$version]" "${CONTROLLER}" ||
   sed -n '/public function installAction()/,/public function reconfigureAction()/p' "${CONTROLLER}" |
       grep -Fq "'operation' =>"; then
    fail "old detached two-parameter setup contract remains"
fi

grep -Fq "'status' => 'unavailable'" "${CONTROLLER}" || fail "passive release failure is not represented without an exception"
grep -Fq 'catch (\Throwable' "${CONTROLLER}" || fail "release-list failure is not contained"
php -l "${CONTROLLER}" >/dev/null
php "${ROOT_DIR}/scripts/test-g07-runtime-api.php"

# GUI installation must be transactional and must not expose a candidate Git HEAD
# as the installed release before setup succeeds.
grep -Fq 'setup_transaction.sh' "${LAUNCHER}" || fail "launcher does not use transactional setup"
grep -Fq 'ACTIVE_RELEASE_FILE=' "${LAUNCHER}" || fail "launcher has no active release marker"
grep -Fq 'umask 022' "${LAUNCHER}" || fail "launcher does not impose runtime-safe file modes"
grep -Fq 'ROLLBACK_DIR=' "${TRANSACTION}" || fail "transaction wrapper has no rollback store"
grep -Fq 'Previous bol-van/zapret2 runtime and service state restored.' "${TRANSACTION}" ||
    fail "transaction wrapper has no successful rollback contract"
grep -Fq 'chmod 0644' "${TRANSACTION}" || fail "transaction wrapper does not normalize readable runtime data"
# Under the original held FD9, configctl would try to acquire the same
# lifecycle lock again. The updater must use the dedicated inherited-FD9
# upstream transport, not borrow durable Lab intent or the public wrapper.
grep -Fq '"${SERVICE_SCRIPT}" upstream-service-start' "${TRANSACTION}" ||
    fail "transaction wrapper does not restore through inherited native FD9"
grep -Fq '"${SERVICE_SCRIPT}" upstream-service-stop' "${TRANSACTION}" ||
    fail "transaction wrapper does not Stop under native FD9"
if grep -Eq '"\$\{SERVICE_SCRIPT\}"[[:space:]]+strategy-lab-(start|stop)' "${TRANSACTION}"; then
    fail "upstream transaction borrows the retired Lab transport"
fi
grep -Fq '"${SERVICE_SCRIPT}" upstream-install' "${TRANSACTION}" ||
    fail "transaction wrapper does not route setup.lock to native FD9"
sh -n "${LAUNCHER}"
sh -n "${TRANSACTION}"

# Each Apply button must show its own spinner. Cross-operation locking stays
# shared, but a Strategies Apply must never animate the upper release button.
grep -Fq 'let releaseApplyPending = false;' "${VIEW}" ||
    fail "release Apply has no independent progress owner"
grep -Fq 'const controlsBusy = !!busy || releaseApplyPending ||' "${VIEW}" ||
    fail "release and Strategies controls no longer share the busy lock"
grep -Fq "toggleClass('fa fa-spinner fa-pulse', releaseApplyPending)" "${VIEW}" ||
    fail "upper Apply spinner is not owned by release Apply"
grep -Fq "toggleClass('fa fa-spinner fa-pulse'," "${VIEW}" ||
    fail "Strategies Apply spinner contract missing"
grep -Fq "                strategiesApplyPending);" "${VIEW}" ||
    fail "lower Apply spinner does not track Strategies Apply"
grep -Fq 'id="reconfigureActProgress"' "${VIEW}" ||
    fail "lower Strategies Apply spinner element is missing"
grep -Fq 'releaseApplyPending = true;' "${VIEW}" ||
    fail "release Apply click does not start its spinner"
grep -Fq 'releaseApplyPending = false;' "${VIEW}" ||
    fail "release Apply does not clear its spinner"
if grep -Fq 'busy = !!busy || strategiesApplyPending || strategiesApplyNeedsReview;' "${VIEW}"; then
    fail "Strategies Apply still animates upper Apply through shared busy"
fi

# Existing GUI state and geometry contract stays intact.
grep -Fq "notInstalled: isRussian ? 'Не установлен' : 'Not installed'" "${VIEW}" ||
    fail "LC-09 not-installed status is not localized"
grep -Fq 'serviceButton.hide()' "${VIEW}" || fail "service control is not hidden without runtime"
grep -Fq "getRuntimeState(\$backend)" "${CONTROLLER}" ||
    fail "runtime installation does not check actual native state"
grep -Fq "isset(\$runtime['reason'])" "${CONTROLLER}" ||
    fail "ambiguous backend status does not block another install"
grep -Fq 'id="zapretServiceControlSlot"' "${VIEW}" || fail "fixed service-control slot is missing"
grep -Fq 'max-content max-content 14ch 12ch 4ch' "${VIEW}" || fail "fixed runtime layout is missing"

grep -Fq '[setup_releases]' "${ACTIONS}" || fail "release-list action is missing"
grep -Fq '[setup_status]' "${ACTIONS}" || fail "runtime-status action is missing"

grep -Fq 'ensureRuntimePolling(false);' "${VIEW}" ||
    fail "successful runtime dispatch does not arm polling independently of busy pulse"
grep -Fq 'releaseApplyDeadlineMs = 10 * 60 * 1000' "${VIEW}" ||
    fail "upstream Apply polling has no bounded review deadline"
grep -Fq 'runtimeStatusInFlight = true' "${VIEW}" ||
    fail "upstream polling can stack concurrent blocked status requests"
grep -Fq 'releaseTerminalOutcome(data, releaseExpectedVersion' "${VIEW}" ||
    fail "upstream terminal state is not correlated with selected release"
if command -v node >/dev/null 2>&1; then
    node "${ROOT_DIR}/scripts/test-gui-upstream-progress.mjs"
    node "${ROOT_DIR}/scripts/test-g07-runtime-status.mjs"
fi

sh "${ROOT_DIR}/scripts/test-setup-runtime-transaction.sh"
echo "PASS: GUI selected-release transaction and fallback contract"
