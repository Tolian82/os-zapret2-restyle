#!/bin/sh
# Actual launcher, separate mock native stdout/stderr, real private log files.
set -eu
SOURCE="$PWD/src/opnsense/scripts/OPNsense/Zapret/backend/launcher.sh"
if [ "$#" -gt 0 ]; then SOURCE=$1; fi
ROOT=$(mktemp -d "/tmp/s05b2b1-launcher.XXXXXXXX") || exit 1
trap 'rm -rf "$ROOT"' EXIT HUP INT TERM
fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$ROOT/mock-daemon" <<'MOCK'
#!/bin/sh
mask=3
while [ "$#" -gt 0 ]; do
    case "$1" in
        -p) shift 2 ;;
        -o) log="$2"; shift 2 ;;
        -m) mask="$2"; shift 2 ;;
        -f) shift ;;
        *) break ;;
    esac
done
# Model only FreeBSD daemon's documented stream selection; no fake PID proof.
case "$mask" in
    2) "$@" 2>> "$log" ;;
    3) "$@" >> "$log" 2>&1 ;;
    *) exit 69 ;;
esac
exit 0
MOCK
cat > "$ROOT/mock-engine" <<'MOCK'
#!/bin/sh
printf '%s\n' 'out of memory' 'PRIVATE_STDOUT=secret.example'
printf '%s\n' 'PRIVATE_STDERR=anothersecret' >&2
case "$PAYLOAD" in
    known) printf '%s\n' 'bind (DIVERT4): Address already in use' >&2 ;;
    contaminated) printf '%s\n' 'bind (DIVERT4): Address already in use secret.example' >&2 ;;
    ambiguous) printf '%s\n' 'out of memory' 'hostlists load failed. this is fatal.' >&2 ;;
    oversized) printf '%4096s\n' 'x' >&2; printf '%s\n' 'out of memory' >&2 ;;
    stdout-only) : ;;
esac
exit 1
MOCK
# Portable test adapter calls the actual private file methods. Production
# CLI requires FreeBSD root, original FD9 and the installed fixed log path.
cat > "$ROOT/mock-python" <<'MOCK'
#!/usr/bin/env python3
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path(sys.argv[1]).parent))
from engine_start_diagnostics import prepare, excerpt_code
try:
    if sys.argv[2] == 'prepare':
        print(prepare(Path(sys.argv[3]), os.geteuid()))
    elif sys.argv[2] == 'excerpt':
        code = excerpt_code(Path(sys.argv[3]), sys.argv[4], os.geteuid())
        if code is not None:
            print(code)
    else:
        sys.exit(64)
except (OSError, ValueError, RuntimeError):
    sys.exit(69)
MOCK
chmod 700 "$ROOT/mock-daemon" "$ROOT/mock-engine" "$ROOT/mock-python"
printf '%s\n' '--filter-tcp=443' > "$ROOT/args"

for MODE in missing stable ready; do
    for PAYLOAD in known stdout-only contaminated ambiguous oversized; do
        export PAYLOAD
        (
            . "$SOURCE"
            LAUNCHER_DAEMON_BIN="$ROOT/mock-daemon"
            PYTHON_RUNTIME="$ROOT/mock-python"
            BACKEND_DIR=$(dirname "$SOURCE")
            common_require_file() { [ -f "$1" ]; }
            common_error() { printf 'ERROR: %s\n' "$*" >&2; }
            launcher_stop() { :; }
            calls=0
            launcher_is_running() {
                calls=$((calls + 1))
                [ "$MODE" = ready ] || { [ "$MODE" = stable ] && [ "$calls" -le 2 ]; }
            }
            sleep() { :; }
            LAUNCHER_STDERR_CODE=stale
            rc=0
            launcher_start_once "$ROOT/mock-engine" "$ROOT/args" \
                "$ROOT/child.pid" "$ROOT/engine.log" 1 || rc=$?
            printf '%s:%s:%s\n' "$rc" "$LAUNCHER_FAILURE_STAGE" "${LAUNCHER_STDERR_CODE:-}" > "$ROOT/result"
        ) > "$ROOT/out" 2>&1 || fail "$MODE/$PAYLOAD fixture execution"
        expected=
        [ "$MODE:$PAYLOAD" = missing:known ] || [ "$MODE:$PAYLOAD" = stable:known ] || expected=none
        if [ "$expected" = none ]; then expected=; else expected=divert4-address-in-use; fi
        case "$MODE" in
            missing) outcome="1:no-live-pid:$expected" ;;
            stable) outcome="1:stability-unverified:$expected" ;;
            ready) outcome="0::" ;;
        esac
        [ "$(cat "$ROOT/result")" = "$outcome" ] || fail "$MODE/$PAYLOAD source result"
        case "$MODE" in
            missing) grep -Fq 'dvtws2 did not create a live PID' "$ROOT/out" || fail 'missing fixed reason' ;;
            stable) grep -Fq 'dvtws2 readiness became unverified during startup stability window' "$ROOT/out" || fail 'stability fixed reason' ;;
        esac
        ! grep -Eq 'PRIVATE_|secret\.example|anothersecret|DIVERT4' "$ROOT/out" || fail 'raw engine data exposed'
        grep -Fq 'PRIVATE_STDOUT=secret.example' "$ROOT/engine.log" || fail 'stdout lost'
        grep -Fq 'PRIVATE_STDERR=anothersecret' "$ROOT/engine.stderr.log" || fail 'stderr lost'
        ! grep -Fq PRIVATE_STDERR "$ROOT/engine.log" || fail 'stderr mixed with stdout'
        ! grep -Fq PRIVATE_STDOUT "$ROOT/engine.stderr.log" || fail 'stdout mixed with stderr'
    done
done

python3 - "$SOURCE" "$ROOT" <<'PY'
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path(sys.argv[1]).parent))
from engine_start_diagnostics import prepare, excerpt_code, ENGINE_STDERR_EXCERPTS
root = Path(sys.argv[2])
log = root / 'engine.log'
err = root / 'engine.stderr.log'
uid = os.geteuid()
# Old descriptors are not allowed to supply new attempt evidence.
old = prepare(log, uid)
with err.open('ab') as previous:
    new = prepare(log, uid)
    assert new != old
    previous.write(b'out of memory\n'); previous.flush()
    assert excerpt_code(log, new, uid) is None
    assert excerpt_code(log, old, uid) is None
for code, text in ENGINE_STDERR_EXCERPTS.items():
    err.write_bytes(b'PRIVATE=hidden.example\n' + text.encode() + b'\n')
    assert excerpt_code(log, new, uid) == code
err.write_bytes(b'out of memory')
assert excerpt_code(log, new, uid) is None
assert log.stat().st_mode & 0o777 == err.stat().st_mode & 0o777 == 0o600
err.unlink()
err.symlink_to(log)
for call in (lambda: prepare(log, uid), lambda: excerpt_code(log, new, uid)):
    try:
        call()
    except (OSError, ValueError):
        pass
    else:
        raise AssertionError('symlink accepted')
assert log.read_bytes() == b''
print('PASS: protected inode, bounded upstream allowlist and stale/symlink refusal')
PY
printf '%s\n' 'PASS: original launcher 15 separate-stream readiness scenarios'
