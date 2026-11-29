#!/bin/sh
set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
LIFECYCLE="${ROOT_DIR}/src/opnsense/scripts/OPNsense/Zapret/strategy_lab/lifecycle.sh"
TEST_ROOT=$(mktemp -d "${TMPDIR:-/tmp}/strategy-lab-restoration.XXXXXX")
trap 'rm -rf "${TEST_ROOT}"' EXIT HUP INT TERM

fail()
{
    echo "FAIL: $*" >&2
    exit 1
}

STATE="${TEST_ROOT}/state"
STARTS="${TEST_ROOT}/starts"
STOPS="${TEST_ROOT}/stops"
TIMEOUT_LOG="${TEST_ROOT}/timeout.log"
SERVICE="${TEST_ROOT}/service"
TIMEOUT="${TEST_ROOT}/timeout"

cat > "${SERVICE}" <<'MOCK'
#!/bin/sh
state=$(cat "${MOCK_STATE}")
case "${1:-}" in
    strategy-lab-status)
        case "${state}" in
            RUNNING) exit 0 ;;
            STOPPED) exit 1 ;;
            INCOMPLETE) exit 2 ;;
            *) exit 3 ;;
        esac
        ;;
    strategy-lab-stop)
        count=$(cat "${MOCK_STOPS}")
        printf '%s\n' $((count + 1)) > "${MOCK_STOPS}"
        printf '%s\n' STOPPED > "${MOCK_STATE}"
        exit 0
        ;;
    strategy-lab-start)
        count=$(cat "${MOCK_STARTS}")
        count=$((count + 1))
        printf '%s\n' "${count}" > "${MOCK_STARTS}"
        case "${MOCK_MODE}" in
            success) printf '%s\n' RUNNING > "${MOCK_STATE}"; exit 0 ;;
            incomplete) printf '%s\n' INCOMPLETE > "${MOCK_STATE}"; exit 1 ;;
            late-running) printf '%s\n' RUNNING > "${MOCK_STATE}"; exit 1 ;;
            stopped-failure) printf '%s\n' STOPPED > "${MOCK_STATE}"; exit 1 ;;
            no-transition) printf '%s\n' STOPPED > "${MOCK_STATE}"; exit 0 ;;
            delayed-running) printf '%s\n' RUNNING > "${MOCK_STATE}"; sleep 2; exit 0 ;;
            *) exit 64 ;;
        esac
        ;;
    *) exit 64 ;;
esac
MOCK
chmod 0755 "${SERVICE}"

cat > "${TIMEOUT}" <<'MOCK'
#!/bin/sh
limit="$1"
shift
printf '%s %s\n' "${limit}" "${2:-}" >> "${MOCK_TIMEOUT_LOG}"
exec "$@"
MOCK
chmod 0755 "${TIMEOUT}"

export MOCK_STATE="${STATE}"
export MOCK_STARTS="${STARTS}"
export MOCK_STOPS="${STOPS}"
export MOCK_TIMEOUT_LOG="${TIMEOUT_LOG}"
STRATEGY_LAB_SERVICE_SCRIPT="${SERVICE}"
STRATEGY_LAB_TIMEOUT_BIN="${TIMEOUT}"
unset STRATEGY_LAB_RESTORE_TIMEOUT 2>/dev/null || true
. "${LIFECYCLE}"

[ "${STRATEGY_LAB_RESTORE_TIMEOUT}" -eq 120 ] ||
    fail 'restoration timeout must cover the qualified native saved Start budget'

reset_fixture()
{
    printf '%s\n' STOPPED > "${STATE}"
    printf '%s\n' 0 > "${STARTS}"
    printf '%s\n' 0 > "${STOPS}"
    : > "${TIMEOUT_LOG}"
}

check_case()
{
    reset_fixture
    printf '%s\n' "$1" > "${STATE}"
    export MOCK_MODE="$2"
    if "$3" 2>"${TEST_ROOT}/restore.stderr"; then rc=0; else rc=$?; fi
    [ "$rc:$(cat "${STARTS}"):$(cat "${STOPS}")" = "$4" ] ||
        fail "$1/$2/$3: rc, Start or Stop count differs from $4"
    [ "$(cat "${STATE}")" = "$5" ] ||
        fail "$1/$2/$3: physical state changed unexpectedly"
    expected_starts=$(printf '%s\n' "$4" | cut -d: -f2)
    [ "$(grep -c '^120 strategy-lab-start$' "${TIMEOUT_LOG}" || true)" -eq "$expected_starts" ] ||
        fail "$1/$2/$3: Start timeout or call count differs"
    if grep -q 'strategy-lab-stop' "${TIMEOUT_LOG}"; then
        fail "$1/$2/$3: unexpected automatic Stop"
    fi
    if [ "$3" = strategy_lab_restore_running_state ]; then
        case "$1" in RUNNING) before=0 ;; STOPPED) before=1 ;; INCOMPLETE) before=2 ;; *) before=3 ;; esac
        grep -Fxq "S13_LAB_RESTORE_BEFORE_RC=$before" "${TEST_ROOT}/restore.stderr" ||
            fail 'initial status diagnostic missing'
        if [ "$expected_starts" -eq 1 ]; then
            case "$2" in success|no-transition) start_rc=0 ;; *) start_rc=1 ;; esac
            grep -Fxq "S13_LAB_RESTORE_START_RC=$start_rc" "${TEST_ROOT}/restore.stderr" ||
                fail 'first Start wrapper diagnostic missing'
        elif grep -q '^S13_LAB_RESTORE_START_RC=' "${TEST_ROOT}/restore.stderr"; then
            fail 'invented Start wrapper result'
        fi
    fi
}

check_case STOPPED incomplete strategy_lab_restore_running_state 1:1:0 INCOMPLETE
check_case STOPPED late-running strategy_lab_restore_running_state 1:1:0 RUNNING
check_case STOPPED stopped-failure strategy_lab_restore_running_state 1:1:0 STOPPED
check_case STOPPED no-transition strategy_lab_restore_running_state 1:1:0 STOPPED
check_case STOPPED success strategy_lab_restore_running_state 0:1:0 RUNNING
check_case RUNNING success strategy_lab_restore_running_state 0:0:0 RUNNING
check_case INCOMPLETE success strategy_lab_restore_running_state 1:0:0 INCOMPLETE
check_case UNKNOWN success strategy_lab_restore_running_state 1:0:0 UNKNOWN
check_case STOPPED success strategy_lab_restore_stopped_state 0:0:0 STOPPED
check_case RUNNING success strategy_lab_restore_stopped_state 1:0:0 RUNNING
check_case INCOMPLETE success strategy_lab_restore_stopped_state 1:0:0 INCOMPLETE

# Real timeout utility: the child publishes RUNNING before its final receipt.
# Scaled deadlines exercise the exact production wrapper without sleeping 120s.
STRATEGY_LAB_TIMEOUT_BIN=/usr/bin/timeout
[ -x "${STRATEGY_LAB_TIMEOUT_BIN}" ] || fail 'real timeout utility unavailable'
for limit in 1 5; do
    reset_fixture
    export MOCK_MODE=delayed-running
    STRATEGY_LAB_RESTORE_TIMEOUT="$limit"
    if strategy_lab_restore_running_state 2>"${TEST_ROOT}/restore.stderr"; then rc=0; else rc=$?; fi
    [ "$(cat "${STARTS}"):$(cat "${STOPS}"):$(cat "${STATE}")" = '1:0:RUNNING' ] ||
        fail 'delayed Start changed physical action count'
    if [ "$limit" -eq 1 ]; then
        [ "$rc" -eq 1 ] || fail 'expired Start was accepted'
        grep -Fxq 'S13_LAB_RESTORE_START_RC=124' "${TEST_ROOT}/restore.stderr" || fail 'real timeout rc missing'
        if grep -q '^S13_LAB_RESTORE_AFTER_RC=' "${TEST_ROOT}/restore.stderr"; then fail 'timeout was treated as success'; fi
    else
        [ "$rc" -eq 0 ] || fail 'bounded delayed Start was refused'
        grep -Fxq 'S13_LAB_RESTORE_START_RC=0' "${TEST_ROOT}/restore.stderr" || fail 'completed wrapper rc missing'
        grep -Fxq 'S13_LAB_RESTORE_AFTER_RC=0' "${TEST_ROOT}/restore.stderr" || fail 'RUNNING not verified'
    fi
done

sh -n "${LIFECYCLE}"
echo 'PASS: Strategy Lab restoration delegates at most one verified STOPPED Start and refuses uncertain transitions without automatic Stop/retry'
