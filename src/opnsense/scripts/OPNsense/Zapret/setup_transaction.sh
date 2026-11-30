#!/bin/sh

# Transactional wrapper around setup.sh install. It keeps the previous upstream
# checkout, compiled binaries, active release marker, and complete service state
# available until the selected release has been built and activated successfully.

SETUP_SCRIPT="${SETUP_SCRIPT:-/usr/local/opnsense/scripts/OPNsense/Zapret/setup.sh}"
SERVICE_SCRIPT="${SERVICE_SCRIPT:-/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh}"
CONFIGCTL="${CONFIGCTL:-/usr/local/sbin/configctl}"
GIT_BIN="${GIT_BIN:-/usr/local/bin/git}"
FIND_BIN="${FIND_BIN:-/usr/bin/find}"
ZAPRET_DIR="${ZAPRET_DIR:-/usr/local/etc/zapret2}"
STATE_DIR="${STATE_DIR:-/var/db/zapret2-restyle}"
SETUP_STATUS="${SETUP_STATUS:-${STATE_DIR}/setup.status}"
ACTIVE_RELEASE_FILE="${ACTIVE_RELEASE_FILE:-${STATE_DIR}/runtime.release}"
ROLLBACK_DIR="${ROLLBACK_DIR:-${STATE_DIR}/runtime-rollback}"
MODE="${1:-install}"
VERSION="${2:-}"
SETUP_OPERATION_ID="${ZAPRET_SETUP_OPERATION_ID:-}"
FIRST_INSTALL_STAGE="${FIRST_INSTALL_STAGE:-${ZAPRET_DIR}.first-install}"
FIRST_INSTALL_MARKER="${FIRST_INSTALL_MARKER:-${STATE_DIR}/first-install.intent}"
RUN_DIR="${RUN_DIR:-/var/run/zapret2-restyle}"
LOCKF_BIN="${LOCKF_BIN:-/usr/bin/lockf}"
SETUP_LOCK_FILE="${SETUP_LOCK_FILE:-${RUN_DIR}/setup.lock}"
EXTRA_PYTHON="${EXTRA_PYTHON:-/usr/local/opnsense/scripts/OPNsense/Zapret/python_runtime.sh}"
EXTRA_GUARD="${EXTRA_GUARD:-/usr/local/opnsense/scripts/OPNsense/Zapret/extra_resources_upstream_guard.py}"
EXTRA_INVENTORY_CACHE="${EXTRA_INVENTORY_CACHE:-/usr/local/opnsense/scripts/OPNsense/Zapret/extra_resources_inventory_cache.py}"

set -eu
umask 022

refresh_inventory_help_cache()
{
    # Safe, nonessential display snapshot. Never relax native transaction
    # rollback or turn a valid upstream switch into false failure.
    if [ -f "${EXTRA_INVENTORY_CACHE}" ] && [ -x "${EXTRA_PYTHON}" ]; then
        if ! "${EXTRA_PYTHON}" "${EXTRA_INVENTORY_CACHE}" refresh >/dev/null; then
            echo "WARNING: Strategies resource inventory cache refresh failed" >&2
        fi
    fi
}

release_tag_valid()
{
    printf '%s\n' "$1" | grep -Eq '^v[0-9]+(\.[0-9]+)+$'
}

status_write()
{
    mkdir -p "${STATE_DIR}"
    printf '%s\n' "$1" > "${SETUP_STATUS}"
}

write_active_release()
{
    _release="$1"
    release_tag_valid "${_release}" || return 1

    mkdir -p "${STATE_DIR}"
    _temporary=$(mktemp "${STATE_DIR}/runtime.release.XXXXXX") || return 1
    case "${2:-legacy}" in
        legacy)
            printf '%s\n' "${_release}" > "${_temporary}" || {
                rm -f "${_temporary}"
                return 1
            }
            ;;
        bound)
            # Only THIS original writer publishes the child make output.
            # The original guard returns verified bytes and never writes.
            if [ "${ACTIVE_RELEASE_FILE}" != "${STATE_DIR}/runtime.release" ] ||
               [ -L "${STATE_DIR}" ] || [ -L "${ACTIVE_RELEASE_FILE}" ] ||
               [ "${SETUP_TRANSACTION_LOCK_OWNER:-0}" != 1 ] ||
               [ "${UPSTREAM_RUNTIME_LIFECYCLE_OWNER:-0}" != 1 ] ||
               [ "${STRATEGY_LAB_LIFECYCLE_OWNER:-0}" != 1 ] ||
               ! ( : >&9 ) 2>/dev/null ||
               ! backup_evidence write-built-release-record "${_release}" > "${_temporary}"; then
                rm -f "${_temporary}"
                return 69
            fi
            if [ "$(wc -l < "${_temporary}" | tr -d '[:space:]')" != 3 ] ||
               [ "$(sed -n '1p' "${_temporary}")" != "${_release}" ] ||
               ! sed -n '2p' "${_temporary}" | grep -Eq '^commit=[0-9a-f]{40}$' ||
               ! sed -n '3p' "${_temporary}" | grep -Eq '^engine_sha256=[0-9a-f]{64}$' ||
               [ "$(wc -c < "${_temporary}" | tr -d '[:space:]')" -gt 192 ]; then
                rm -f "${_temporary}"
                return 69
            fi
            ;;
        first-bound)
            # Original built intent is the provenance; Python only re-reads.
            if [ "${ACTIVE_RELEASE_FILE}" != "${STATE_DIR}/runtime.release" ] ||
               [ -L "${STATE_DIR}" ] || [ -L "${ACTIVE_RELEASE_FILE}" ] ||
               [ "${SETUP_TRANSACTION_LOCK_OWNER:-0}" != 1 ] ||
               [ "${UPSTREAM_RUNTIME_LIFECYCLE_OWNER:-0}" != 1 ] ||
               [ "${STRATEGY_LAB_LIFECYCLE_OWNER:-0}" != 1 ] ||
               ! ( : >&9 ) 2>/dev/null ||
               ! first_install_record_matches "${ZAPRET_DIR}"; then
                rm -f "${_temporary}"
                return 69
            fi
            printf '%s\ncommit=%s\nengine_sha256=%s\n' \
                "${_release}" "${FIRST_INSTALL_COMMIT}" "${FIRST_INSTALL_SHA}" > "${_temporary}" || {
                rm -f "${_temporary}"
                return 69
            }
            ;;
        *)
            rm -f "${_temporary}"
            return 64
            ;;
    esac
    if ! chmod 0644 "${_temporary}" ||
       ! mv -f "${_temporary}" "${ACTIVE_RELEASE_FILE}"; then
        rm -f "${_temporary}"
        return 1
    fi
    if [ "${2:-legacy}" = bound ] || [ "${2:-legacy}" = first-bound ]; then
        sync || return 1
    fi
}


# The original setup shell is the ONLY writer of runtime.release. Consume
# the sealed old bytes/absence from the existing rollback evidence as data,
# never source/eval it and never let Python write the active marker.
restore_original_release_marker()
{
    [ "${ACTIVE_RELEASE_FILE}" = "${STATE_DIR}/runtime.release" ] || return 69
    [ -d "${STATE_DIR}" ] && [ ! -L "${STATE_DIR}" ] || return 69
    [ ! -L "${ACTIVE_RELEASE_FILE}" ] && {
        [ ! -e "${ACTIVE_RELEASE_FILE}" ] || [ -f "${ACTIVE_RELEASE_FILE}" ]
    } || return 69
    _original_frame_tmp=$(mktemp "${STATE_DIR}/runtime.release.frame.XXXXXXXX") || return 69
    if ! backup_evidence export-original-release "${PREVIOUS_BINARIES}" \
         "${PREVIOUS_RELEASE}" "${PREVIOUS_COMMIT}" > "${_original_frame_tmp}"; then
        rm -f "${_original_frame_tmp}"
        return 69
    fi
    IFS= read -r _original_frame_kind < "${_original_frame_tmp}" || {
        rm -f "${_original_frame_tmp}"
        return 69
    }
    case "${_original_frame_kind}" in
        LEGACY)
            if ! printf 'LEGACY\n' | cmp -s "${_original_frame_tmp}" -; then
                rm -f "${_original_frame_tmp}"
                return 69
            fi
            rm -f "${_original_frame_tmp}"
            # A PRE-_219 interrupted transaction had only a one-line marker.
            # It cannot be promoted to a build-bound receipt on rollback.
            write_active_release "${PREVIOUS_RELEASE}" || return 70
            ;;
        ABSENT)
            if ! printf 'ABSENT\n' | cmp -s "${_original_frame_tmp}" -; then
                rm -f "${_original_frame_tmp}"
                return 69
            fi
            rm -f "${_original_frame_tmp}"
            # Original state was ABSENCE, not a guessed Git tag. Unlink only
            # the canonical marker that this setup transaction may have made.
            rm -f "${ACTIVE_RELEASE_FILE}" || return 70
            ;;
        PRESENT)
            _original_marker_tmp=$(mktemp "${STATE_DIR}/runtime.release.XXXXXXXX") || {
                rm -f "${_original_frame_tmp}"
                return 70
            }
            if ! sed '1d' "${_original_frame_tmp}" > "${_original_marker_tmp}" ||
               ! chmod 0644 "${_original_marker_tmp}" ||
               ! mv -f "${_original_marker_tmp}" "${ACTIVE_RELEASE_FILE}"; then
                rm -f "${_original_marker_tmp}" "${_original_frame_tmp}"
                return 70
            fi
            rm -f "${_original_frame_tmp}"
            ;;
        *)
            rm -f "${_original_frame_tmp}"
            return 69
            ;;
    esac
    # Durable marker publication must precede native service restoration.
    sync
}

read_active_release()
{
    _release=""
    if [ -r "${ACTIVE_RELEASE_FILE}" ]; then
        IFS= read -r _release < "${ACTIVE_RELEASE_FILE}" || true
        if release_tag_valid "${_release}"; then
            printf '%s\n' "${_release}"
            return 0
        fi
    fi

    if [ -x "${GIT_BIN}" ] && [ -d "${ZAPRET_DIR}/.git" ]; then
        _release=$("${GIT_BIN}" -C "${ZAPRET_DIR}" describe --tags --exact-match HEAD 2>/dev/null || true)
        if release_tag_valid "${_release}"; then
            printf '%s\n' "${_release}"
            return 0
        fi
    fi

    return 1
}

normalize_runtime_permissions()
{
    [ -d "${ZAPRET_DIR}" ] || return 1

    if [ -d "${ZAPRET_DIR}/lua" ]; then
        "${FIND_BIN}" "${ZAPRET_DIR}/lua" -type d -exec chmod 0755 {} +
        "${FIND_BIN}" "${ZAPRET_DIR}/lua" -type f -exec chmod 0644 {} +
    fi

    if [ -d "${ZAPRET_DIR}/files" ]; then
        "${FIND_BIN}" "${ZAPRET_DIR}/files" -type d -exec chmod 0755 {} +
        "${FIND_BIN}" "${ZAPRET_DIR}/files" -type f -exec chmod 0644 {} +
    fi

    if [ -d "${ZAPRET_DIR}/binaries/my" ]; then
        "${FIND_BIN}" "${ZAPRET_DIR}/binaries/my" -type d -exec chmod 0755 {} +
        "${FIND_BIN}" "${ZAPRET_DIR}/binaries/my" -type f -exec chmod 0755 {} +
    fi

    return 0
}

service_state()
{
    # Preserve the *status command's* exit code. An if with no else returns
    # 0 on a false test in POSIX sh, accidentally treating stopped (1) or
    # incomplete/unknown (2+) native ownership as RUNNING.
    # Under the original native FD9, never recursively acquire lifecycle.lock.
    _status_mode=status
    if [ "${UPSTREAM_RECOVERY_LIFECYCLE_OWNER:-0}" = 1 ] ||
       [ "${UPSTREAM_RUNTIME_LIFECYCLE_OWNER:-0}" = 1 ]; then
        _status_mode=upstream-service-status
    fi
    if "${SERVICE_SCRIPT}" "${_status_mode}" >/dev/null 2>&1; then
        return 0
    else
        return $?
    fi
}

configctl_exact_ok()
{
    _output=$("${CONFIGCTL}" "$@" 2>&1) || {
        printf '%s\n' "${_output}" >&2
        return 1
    }

    if [ "${_output}" != "OK" ]; then
        printf '%s\n' "${_output}" >&2
        return 1
    fi

    return 0
}

extra_resources_upstream_guard()
{
    [ -f "${STATE_DIR}/extra-resources/installed.json" ] ||
        [ -L "${STATE_DIR}/extra-resources/installed.json" ] || return 0
    [ -x "${EXTRA_PYTHON}" ] && [ -r "${EXTRA_GUARD}" ] || {
        echo "ERROR: managed resource recovery guard unavailable" >&2
        return 69
    }
    ZAPRET_DIR="${ZAPRET_DIR}" STATE_DIR="${STATE_DIR}" \
    ROLLBACK_DIR="${ROLLBACK_DIR}" GIT_BIN="${GIT_BIN}" \
        "${EXTRA_PYTHON}" "${EXTRA_GUARD}" "$@"
}


# Always invoke the evidence guard, including when no Additional Resources
# manifest exists; absence itself is part of the sealed pre-mutation identity.
backup_evidence()
{
    [ -x "${EXTRA_PYTHON}" ] && [ -r "${EXTRA_GUARD}" ] || return 69
    ZAPRET_DIR="${ZAPRET_DIR}" STATE_DIR="${STATE_DIR}" \
    ROLLBACK_DIR="${ROLLBACK_DIR}" GIT_BIN="${GIT_BIN}" \
        "${EXTRA_PYTHON}" "${EXTRA_GUARD}" "$@"
}

# A minimal, strict, non-executable checkpoint. Do not source or eval it.
# The file is written atomically and synced BEFORE any runtime mutation.
write_recovery_checkpoint()
{
    _checkpoint_phase="$1"
    case "${_checkpoint_phase}" in prepared|mutating) ;; *) return 64 ;; esac
    _saved_commit="${PREVIOUS_COMMIT:-none}"
    _saved_release="${PREVIOUS_RELEASE:-none}"
    if [ "${_saved_commit}" != none ]; then
        printf '%s\n' "${_saved_commit}" | grep -Eq '^[0-9a-f]{40}$' || return 65
    fi
    if [ "${_saved_release}" != none ]; then
        release_tag_valid "${_saved_release}" || return 65
    fi
    case "${SERVICE_WAS_RUNNING}" in 0|1) ;; *) return 65 ;; esac
    case "${PREVIOUS_BINARIES}" in 0|1) ;; *) return 65 ;; esac
    [ -d "${ROLLBACK_DIR}" ] && [ ! -L "${ROLLBACK_DIR}" ] || return 69
    [ ! -L "${ROLLBACK_DIR}/checkpoint" ] || return 69
    _tmp=$(mktemp "${ROLLBACK_DIR}/checkpoint.XXXXXXXX") || return 1
    if ! {
        printf 'schema=2\nprevious_commit=%s\nprevious_release=%s\n' "${_saved_commit}" "${_saved_release}"
        printf 'service_was_running=%s\nprevious_binaries=%s\n' "${SERVICE_WAS_RUNNING}" "${PREVIOUS_BINARIES}"
        printf 'phase=%s\n' "${_checkpoint_phase}"
    } > "${_tmp}" || ! chmod 0600 "${_tmp}" || ! mv -f "${_tmp}" "${ROLLBACK_DIR}/checkpoint"; then
        rm -f "${_tmp}"
        return 1
    fi
    # Flush file + directory metadata as a single conservative pre-mutation
    # barrier on both FreeBSD and Linux; do not switch runtime if it fails.
    sync
}

read_recovery_checkpoint()
{
    _checkpoint="${ROLLBACK_DIR}/checkpoint"
    [ -d "${ROLLBACK_DIR}" ] && [ ! -L "${ROLLBACK_DIR}" ] || return 69
    [ -f "${_checkpoint}" ] && [ ! -L "${_checkpoint}" ] || return 69
    [ "$(wc -l < "${_checkpoint}" | tr -d '[:space:]')" = 6 ] || return 69
    _schema=$(sed -n '1p' "${_checkpoint}")
    _commit=$(sed -n '2p' "${_checkpoint}")
    _release=$(sed -n '3p' "${_checkpoint}")
    _service=$(sed -n '4p' "${_checkpoint}")
    _binaries=$(sed -n '5p' "${_checkpoint}")
    _phase=$(sed -n '6p' "${_checkpoint}")
    case "${_schema}" in
        schema=1) RECOVERY_SCHEMA=1 ;; # Legacy: prepared-only verified cleanup.
        schema=2) RECOVERY_SCHEMA=2 ;; # Pre-mutation sealed binary/manifest evidence.
        *) return 69 ;;
    esac
    case "${_commit}" in previous_commit=*) PREVIOUS_COMMIT=${_commit#previous_commit=} ;; *) return 69 ;; esac
    case "${_release}" in previous_release=*) PREVIOUS_RELEASE=${_release#previous_release=} ;; *) return 69 ;; esac
    case "${_service}" in service_was_running=*) SERVICE_WAS_RUNNING=${_service#service_was_running=} ;; *) return 69 ;; esac
    case "${_binaries}" in previous_binaries=*) PREVIOUS_BINARIES=${_binaries#previous_binaries=} ;; *) return 69 ;; esac
    case "${_phase}" in phase=*) RECOVERY_PHASE=${_phase#phase=} ;; *) return 69 ;; esac
    case "${RECOVERY_PHASE}" in prepared|mutating) ;; *) return 69 ;; esac
    case "${SERVICE_WAS_RUNNING}:${PREVIOUS_BINARIES}" in 0:0|0:1|1:0|1:1) ;; *) return 69 ;; esac
    if [ "${PREVIOUS_COMMIT}" != none ]; then
        printf '%s\n' "${PREVIOUS_COMMIT}" | grep -Eq '^[0-9a-f]{40}$' || return 69
    fi
    if [ "${PREVIOUS_RELEASE}" != none ]; then
        release_tag_valid "${PREVIOUS_RELEASE}" || return 69
    fi
}

inspect_interrupted_recovery()
{
    # Read-only; serialized by the existing setup.lock, not the firewall FD9.
    if [ ! -e "${ROLLBACK_DIR}" ] && [ ! -L "${ROLLBACK_DIR}" ]; then
        printf 'recovery=none\n'
        return 0
    fi
    if ! read_recovery_checkpoint; then
        printf 'recovery=unverified\n'
        return 69
    fi
    if [ "${RECOVERY_PHASE}" = prepared ]; then
        printf 'recovery=prepared\n'
    else
        printf 'recovery=required\n'
    fi
    printf 'phase=%s\nprevious_commit=%s\nprevious_release=%s\n' "${RECOVERY_PHASE}" "${PREVIOUS_COMMIT}" "${PREVIOUS_RELEASE}"
    printf 'service_was_running=%s\nprevious_binaries=%s\n' "${SERVICE_WAS_RUNNING}" "${PREVIOUS_BINARIES}"
    if [ -e "${ROLLBACK_DIR}/target-identity.json" ] || [ -L "${ROLLBACK_DIR}/target-identity.json" ]; then
        backup_evidence inspect-target || {
            printf 'target_identity=unverified\n'
            return 69
        }
        if [ "${RECOVERY_PHASE}" = mutating ]; then
            # Diagnostic only. A classified old/target match never authorizes
            # reset --hard on a dirty checkout or overrides STOPPED-only recovery.
            backup_evidence inspect-checkout || {
                printf 'checkout_origin=unverified\n'
                return 69
            }
        fi
    else
        printf 'target_identity=unavailable\n'
    fi
}

# A snapshot still marked "prepared" was fully persisted before *any*
# chmod/checkout/service operation. Only this narrow state can be released
# without restoring a runtime; anything potentially mutating stays blocked.
verify_prepared_recovery()
{
    if ! read_recovery_checkpoint || [ "${RECOVERY_PHASE}" != prepared ]; then
        echo "ERROR: recovery evidence is missing, malformed, or may have mutated runtime" >&2
        return 69
    fi
    # Without a complete previous identity, we cannot attest that the
    # checkout and release marker stayed unchanged during the interruption.
    [ "${PREVIOUS_COMMIT}" != none ] && [ "${PREVIOUS_RELEASE}" != none ] || return 69
    [ -x "${GIT_BIN}" ] && [ -d "${ZAPRET_DIR}/.git" ] || return 69
    _current_commit=$("${GIT_BIN}" -C "${ZAPRET_DIR}" rev-parse --verify HEAD 2>/dev/null) || return 69
    [ "${_current_commit}" = "${PREVIOUS_COMMIT}" ] || return 69
    if [ "${RECOVERY_SCHEMA}" = 1 ]; then
        [ -f "${ACTIVE_RELEASE_FILE}" ] && [ ! -L "${ACTIVE_RELEASE_FILE}" ] || return 69
        _current_release=$(cat "${ACTIVE_RELEASE_FILE}") || return 69
        [ "${_current_release}" = "${PREVIOUS_RELEASE}" ] || return 69
    else
        # Schema3 proves the old bytes/absence; legacy schema2 retains its
        # original single-line contract. Neither may drop changed PREPARED.
        [ "${ACTIVE_RELEASE_FILE}" = "${STATE_DIR}/runtime.release" ] || return 69
        backup_evidence verify-prepared-original-release "${PREVIOUS_BINARIES}" \
            "${PREVIOUS_RELEASE}" "${PREVIOUS_COMMIT}" || return 69
    fi

    if service_state; then
        _running=1
    else
        _state=$?
        [ "${_state}" -eq 1 ] || return 69
        _running=0
    fi
    [ "${_running}" = "${SERVICE_WAS_RUNNING}" ] || return 69

    # Reject unknown data or symlinked backup entries. No foreign content is
    # removed merely because it sits beside the checkpoint.
    for _entry in "${ROLLBACK_DIR}"/* "${ROLLBACK_DIR}"/.[!.]* "${ROLLBACK_DIR}"/..?*; do
        [ -e "${_entry}" ] || [ -L "${_entry}" ] || continue
        case "${_entry##*/}" in
            checkpoint|binaries|extra-managed|untracked-resources) ;;
            backup-attestation.json) [ "${RECOVERY_SCHEMA}" = 2 ] || return 69 ;;
            *) return 69 ;;
        esac
    done
    [ ! -L "${ROLLBACK_DIR}/binaries" ] && [ ! -L "${ROLLBACK_DIR}/extra-managed" ] &&
        [ ! -L "${ROLLBACK_DIR}/untracked-resources" ] || return 69
    if [ "${PREVIOUS_BINARIES}" -eq 1 ]; then
        # Snapshot creation stores only binaries/my. Foreign siblings must not
        # be swept up by rm -rf, even when the actual binary bytes match.
        for _saved_entry in "${ROLLBACK_DIR}/binaries"/* "${ROLLBACK_DIR}/binaries"/.[!.]* "${ROLLBACK_DIR}/binaries"/..?*; do
            [ -e "${_saved_entry}" ] || [ -L "${_saved_entry}" ] || continue
            [ "${_saved_entry}" = "${ROLLBACK_DIR}/binaries/my" ] || return 69
        done
        [ -d "${ROLLBACK_DIR}/binaries/my" ] && [ ! -L "${ROLLBACK_DIR}/binaries/my" ] || return 69
        [ -d "${ZAPRET_DIR}/binaries/my" ] && [ ! -L "${ZAPRET_DIR}/binaries/my" ] || return 69
        [ -z "$("${FIND_BIN}" "${ROLLBACK_DIR}/binaries/my" -type l -print)" ] || return 69
        [ -z "$("${FIND_BIN}" "${ZAPRET_DIR}/binaries/my" -type l -print)" ] || return 69
        diff -r "${ROLLBACK_DIR}/binaries/my" "${ZAPRET_DIR}/binaries/my" >/dev/null || return 69
    else
        [ ! -e "${ROLLBACK_DIR}/binaries" ] && [ ! -L "${ROLLBACK_DIR}/binaries" ] || return 69
        [ ! -e "${ZAPRET_DIR}/binaries/my" ] && [ ! -L "${ZAPRET_DIR}/binaries/my" ] || return 69
    fi

    if [ ! -f "${STATE_DIR}/extra-resources/installed.json" ] &&
       { [ -e "${ROLLBACK_DIR}/extra-managed" ] || [ -L "${ROLLBACK_DIR}/extra-managed" ]; }; then
        return 69
    fi
    # A prepared checkpoint must prove BOTH unchanged live managed files
    # and immutable saved backup bytes. The saved-byte check alone is also
    # useful when a mutating checkout legitimately removed live resources.
    extra_resources_upstream_guard verify || return 69
    extra_resources_upstream_guard verify-snapshot || return 69
    if [ "${RECOVERY_SCHEMA}" = 2 ]; then
        backup_evidence verify-evidence "${PREVIOUS_BINARIES}" || return 69
        backup_evidence verify-live-untracked || return 69
    else
        # Legacy prepared-only snapshots cannot be promoted to safe mutating
        # recovery; unchanged-live diff above is the sole cleanup proof.
        [ ! -e "${ROLLBACK_DIR}/backup-attestation.json" ] &&
            [ ! -L "${ROLLBACK_DIR}/backup-attestation.json" ] || return 69
    fi
    return 0
}

# This mode is intentionally restricted to a COMPLETELY stopped native owner.
# It never stops a running process or guesses who owns incomplete IPFW state.
# The dispatcher holds setup.lock -> original native lifecycle FD9 until the
# final semantic status check; any preflight failure leaves every byte alone.
recover_mutating_stopped()
{
    if [ "${SETUP_TRANSACTION_LOCK_OWNER:-0}" != 1 ] ||
       [ "${UPSTREAM_RECOVERY_LIFECYCLE_OWNER:-0}" != 1 ] ||
       ! ( : >&9 ) 2>/dev/null; then
        echo "ERROR: both setup.lock and native lifecycle FD9 are required" >&2
        return 75
    fi
    if ! read_recovery_checkpoint || [ "${RECOVERY_SCHEMA}" != 2 ] ||
       [ "${RECOVERY_PHASE}" != mutating ] ||
       [ "${PREVIOUS_COMMIT}" = none ] ||
       [ "${PREVIOUS_RELEASE}" = none ]; then
        echo "ERROR: RECOVERY_REQUIRED: unverified or legacy mutating checkpoint" >&2
        return 69
    fi
    # An interrupted checkout may replace live Lua/BIN. Verify saved bytes
    # only, plus the raw original manifest, not the modified live files.
    backup_evidence verify-evidence "${PREVIOUS_BINARIES}" || return 69
    # No unexpected/linked evidence is allowed to be swept up by cleanup.
    for _entry in "${ROLLBACK_DIR}"/* "${ROLLBACK_DIR}"/.[!.]* "${ROLLBACK_DIR}"/..?*; do
        [ -e "${_entry}" ] || [ -L "${_entry}" ] || continue
        case "${_entry##*/}" in
            checkpoint|backup-attestation.json|target-identity.json|binaries|extra-managed|untracked-resources) ;;
            *) echo "ERROR: RECOVERY_REQUIRED: foreign upstream backup entry" >&2; return 69 ;;
        esac
        [ ! -L "${_entry}" ] || return 69
    done
    if [ -e "${ROLLBACK_DIR}/target-identity.json" ] || [ -L "${ROLLBACK_DIR}/target-identity.json" ]; then
        backup_evidence verify-target || return 69
    fi
    [ ! -L "${ZAPRET_DIR}/binaries" ] &&
        [ ! -L "${ZAPRET_DIR}/binaries/my" ] || return 69
    [ -x "${GIT_BIN}" ] && [ -d "${ZAPRET_DIR}/.git" ] &&
        [ ! -L "${ZAPRET_DIR}/.git" ] || return 69
    "${GIT_BIN}" -C "${ZAPRET_DIR}" cat-file -e "${PREVIOUS_COMMIT}^{commit}" >/dev/null 2>&1 || return 69
    # Prevent restoring a tag name which does not resolve to the saved commit.
    _release_commit=$("${GIT_BIN}" -C "${ZAPRET_DIR}" rev-parse --verify "${PREVIOUS_RELEASE}^{commit}" 2>/dev/null) || return 69
    [ "${_release_commit}" = "${PREVIOUS_COMMIT}" ] || return 69
    _recovery_head=$("${GIT_BIN}" -C "${ZAPRET_DIR}" rev-parse --verify HEAD 2>/dev/null) || return 69
    printf '%s\n' "${_recovery_head}" | grep -Eq '^[0-9a-f]{40}$' || return 69
    # Never run reset --hard across uncommitted tracked user changes or a
    # partially checked-out dirty tree. Such a case needs owner investigation.
    _recovery_dirty=$("${GIT_BIN}" -C "${ZAPRET_DIR}" status --porcelain --untracked-files=no 2>/dev/null) || return 69
    [ -z "${_recovery_dirty}" ] || {
        echo "ERROR: RECOVERY_REQUIRED: upstream tree has uncommitted tracked changes" >&2
        return 69
    }
    # The only safe automated action is on a verified STOPPED native owner.
    if service_state; then
        echo "ERROR: RECOVERY_REQUIRED: service is running; no automatic Stop" >&2
        return 69
    else
        [ "$?" -eq 1 ] || {
            echo "ERROR: RECOVERY_REQUIRED: incomplete or foreign service owner" >&2
            return 69
        }
    fi
    # From this point only an explicitly owner-requested recovery can mutate.
    # Do not remove the journal until Git, saved resources and native lifecycle
    # have all been semantically restored.
    if ! restore_previous_checkout; then
        echo "ERROR: RESTORE_FAILED: original upstream checkout/binaries not restored" >&2
        status_write failed || true
        return 70
    fi
    _restored_head=$("${GIT_BIN}" -C "${ZAPRET_DIR}" rev-parse --verify HEAD 2>/dev/null) || return 70
    [ "${_restored_head}" = "${PREVIOUS_COMMIT}" ] || return 70
    extra_resources_upstream_guard verify || return 70
    backup_evidence verify-evidence "${PREVIOUS_BINARIES}" || return 70
    backup_evidence verify-live-untracked || return 70
    if [ "${PREVIOUS_BINARIES}" -eq 1 ]; then
        diff -r "${ROLLBACK_DIR}/binaries/my" "${ZAPRET_DIR}/binaries/my" >/dev/null || return 70
    else
        [ ! -e "${ZAPRET_DIR}/binaries/my" ] || return 70
    fi
    restore_original_release_marker || return 70
    if [ "${SERVICE_WAS_RUNNING}" -eq 1 ]; then
        "${SERVICE_SCRIPT}" upstream-service-start >/dev/null 2>&1 || {
            echo "ERROR: RESTORE_FAILED: native service refused Start" >&2
            return 70
        }
        service_state || return 70
    else
        if service_state; then
            return 70
        else
            [ "$?" -eq 1 ] || return 70
        fi
    fi
    rm -rf "${ROLLBACK_DIR}" || return 70
    refresh_inventory_help_cache
    status_write failed || return 70
    echo "RECOVERY_MUTATING_RESTORED: original upstream checkout and native service state verified"
}

recover_prepared()
{
    # Serialized by the exact same setup.lock as install/inspect. Never call
    # rollback_runtime() or any native Stop/Start from this action.
    if ! verify_prepared_recovery; then
        echo "ERROR: RECOVERY_REQUIRED: prepared snapshot cannot be verified; preserving evidence" >&2
        return 69
    fi
    rm -rf "${ROLLBACK_DIR}" || return 1
    status_write failed || return 1
    echo "RECOVERY_PREPARED_CLEARED: previous runtime and service are unchanged"
}

prepare_rollback()
{
    # A previous interrupted upgrade may still own backups. Never erase its
    # rollback evidence before explicit audited recovery.
    if [ -e "${ROLLBACK_DIR}" ] || [ -L "${ROLLBACK_DIR}" ]; then
        echo "ERROR: RECOVERY_REQUIRED: previous upstream rollback snapshot exists: ${ROLLBACK_DIR}" >&2
        return 69
    fi
    PREVIOUS_COMMIT=""
    PREVIOUS_RELEASE=""
    PREVIOUS_BINARIES=0

    if _release=$(read_active_release); then
        PREVIOUS_RELEASE="${_release}"
    fi

    if [ -x "${GIT_BIN}" ] && [ -d "${ZAPRET_DIR}/.git" ]; then
        PREVIOUS_COMMIT=$("${GIT_BIN}" -C "${ZAPRET_DIR}" rev-parse --verify HEAD 2>/dev/null || true)
    fi

    # No checkout, service or IPFW mutation has happened at this point.
    # Discard ONLY our own incomplete snapshot if pre-mutation preparation
    # fails. A preexisting interrupted snapshot is rejected above.
    mkdir -p "${STATE_DIR}" || return 1
    mkdir "${ROLLBACK_DIR}" || return 1

    if [ -d "${ZAPRET_DIR}/binaries/my" ]; then
        if ! mkdir -p "${ROLLBACK_DIR}/binaries" ||
           ! cp -Rp "${ZAPRET_DIR}/binaries/my" "${ROLLBACK_DIR}/binaries/"; then
            echo "ERROR: previous binaries could not be snapshotted" >&2
            rm -rf "${ROLLBACK_DIR}" || true
            return 1
        fi
        PREVIOUS_BINARIES=1
    fi

    if ! extra_resources_upstream_guard snapshot; then
        # This guard only reads runtime bytes and writes its own backup.
        echo "ERROR: managed-resource snapshot preparation failed" >&2
        rm -rf "${ROLLBACK_DIR}" || true
        return 1
    fi
    # Seal all original non-Git Lua/BIN, even files without plugin ownership,
    # before checkout or service mutation. Automatic deletion is NOT enabled.
    if ! backup_evidence snapshot-untracked; then
        echo "ERROR: full untracked-resource snapshot preparation failed" >&2
        rm -rf "${ROLLBACK_DIR}" || true
        return 1
    fi
    # Refuse to arm a transaction that could not later identify its original
    # exact release/checkout. Seal all backup and manifest digests BEFORE the
    # recoverable checkpoint and before any mutation.
    if [ -z "${PREVIOUS_COMMIT}" ] || [ -z "${PREVIOUS_RELEASE}" ] ||
       ! backup_evidence snapshot-evidence "${PREVIOUS_BINARIES}"; then
        echo "ERROR: original runtime identity or backup attestation unavailable" >&2
        rm -rf "${ROLLBACK_DIR}" || true
        return 1
    fi
    # A power cut can now distinguish legacy backups from schema-2 evidence.
    if ! write_recovery_checkpoint prepared; then
        echo "ERROR: durable recovery checkpoint could not be prepared" >&2
        rm -rf "${ROLLBACK_DIR}" || true
        return 1
    fi
    return 0
}

# A failed build can return normally AFTER an upstream checkout has partly
# rewritten the index/worktree. Native FD9 prevents competing service actions,
# but does not serialize a user's direct Git edits. Never let the automatic
# rollback's reset --hard silently discard tracked bytes: this same gate also
# applies to explicit stopped-owner recovery.
require_clean_recovery_checkout()
{
    [ -x "${GIT_BIN}" ] && [ -d "${ZAPRET_DIR}/.git" ] &&
        [ ! -L "${ZAPRET_DIR}/.git" ] || return 69
    _tracked_status=$("${GIT_BIN}" -C "${ZAPRET_DIR}" status --porcelain --untracked-files=no 2>/dev/null) || {
        echo "ERROR: RECOVERY_REQUIRED: cannot inspect tracked upstream files; saved evidence retained" >&2
        return 69
    }
    if [ -n "${_tracked_status}" ]; then
        echo "ERROR: RECOVERY_REQUIRED: tracked upstream checkout is dirty; old/target origin is not durably attested; saved evidence retained for manual review" >&2
        return 69
    fi
}

restore_previous_checkout()
{
    [ -n "${PREVIOUS_COMMIT}" ] || return 1
    [ -x "${GIT_BIN}" ] || return 1
    [ -d "${ZAPRET_DIR}/.git" ] || return 1

    # Before checkout and AGAIN before reset: a clean HEAD is not enough to
    # prove a partially interrupted index or late direct-user edits are safe.
    require_clean_recovery_checkout || return 1
    "${GIT_BIN}" -C "${ZAPRET_DIR}" checkout --detach "${PREVIOUS_COMMIT}" >/dev/null 2>&1 || return 1
    require_clean_recovery_checkout || return 1
    "${GIT_BIN}" -C "${ZAPRET_DIR}" reset --hard "${PREVIOUS_COMMIT}" >/dev/null 2>&1 || return 1

    if [ "${PREVIOUS_BINARIES}" -eq 1 ] && [ -d "${ROLLBACK_DIR}/binaries/my" ]; then
        rm -rf "${ZAPRET_DIR}/binaries/my" || return 1
        mkdir -p "${ZAPRET_DIR}/binaries" || return 1
        cp -Rp "${ROLLBACK_DIR}/binaries/my" "${ZAPRET_DIR}/binaries/" || return 1
    fi

    normalize_runtime_permissions || return 1
    extra_resources_upstream_guard restore || return 1
    backup_evidence restore-untracked || return 1
    backup_evidence verify-live-untracked || return 1
    # Original checkout may legitimately contain its former unowned Lua/BIN.
    backup_evidence verify-live-untracked || return 1
    return 0
}

# Called ONLY with inherited native FD9. Never let rollback reset Git or
# restore binaries while dvtws2 is still serving from those same paths.
stop_for_upstream_mutation()
{
    if service_state; then
        "${SERVICE_SCRIPT}" upstream-service-stop >/dev/null 2>&1 || return 1
    else
        _stop_state=$?
        [ "${_stop_state}" -eq 1 ] || return 1
    fi
    if service_state; then
        echo "ERROR: upstream transaction cannot prove native STOPPED state" >&2
        return 1
    else
        [ "$?" -eq 1 ]
    fi
}

restore_previous_service_state()
{
    if service_state; then
        _current_state=0
    else
        _current_state=$?
    fi

    case "${_current_state}" in
        0)
            # Under original FD9; recursive external stop would deadlock.
            "${SERVICE_SCRIPT}" upstream-service-stop >/dev/null 2>&1 || return 1
            ;;
        1) ;;
        *) return 1 ;; # Foreign/incomplete owner is NEVER forcibly stopped.
    esac

    if [ "${SERVICE_WAS_RUNNING}" -eq 1 ]; then
        "${SERVICE_SCRIPT}" upstream-service-start >/dev/null 2>&1 || return 1
        service_state || return 1
    else
        if service_state; then
            _final_state=0
        else
            _final_state=$?
        fi
        [ "${_final_state}" -eq 1 ] || return 1
    fi

    return 0
}

rollback_runtime()
{
    echo "Restoring the previously active bol-van/zapret2 runtime..."
    # Never overwrite a checkout with binaries/managed files from an
    # unverified or damaged backup, even during immediate automatic rollback.
    if ! read_recovery_checkpoint || [ "${RECOVERY_SCHEMA}" != 2 ] ||
       [ "${RECOVERY_PHASE}" != mutating ] ||
       ! backup_evidence verify-evidence "${PREVIOUS_BINARIES}"; then
        echo "ERROR: RESTORE_FAILED: saved upstream bytes/manifest not attested; evidence retained" >&2
        return 1
    fi

    if [ -e "${ROLLBACK_DIR}/target-identity.json" ] || [ -L "${ROLLBACK_DIR}/target-identity.json" ]; then
        backup_evidence verify-target || return 1
    fi
    if ! stop_for_upstream_mutation; then
        echo "ERROR: RESTORE_FAILED: cannot prove stopped native owner before rollback" >&2
        return 1
    fi

    if ! restore_previous_checkout; then
        echo "ERROR: previous bol-van/zapret2 checkout could not be restored" >&2
        return 1
    fi

    if [ -n "${PREVIOUS_RELEASE}" ]; then
        restore_original_release_marker || {
            echo "ERROR: exact previous active release marker could not be restored" >&2
            return 1
        }
    fi

    if ! restore_previous_service_state; then
        echo "ERROR: previous zapret service state could not be restored" >&2
        return 1
    fi

    # Retain backups on any failed verification above; remove them only after
    # the previous checkout AND native service state were fully restored.
    rm -rf "${ROLLBACK_DIR}" || return 1
    refresh_inventory_help_cache
    status_write "failed"
    echo "Previous bol-van/zapret2 runtime and service state restored."
    return 0
}


# G03: a new runtime has no previous Git identity to restore. Stage on the
# same filesystem under the original setup.lock and inherited native FD9.
# Only stock configd's three OPNsense/Zapret template outputs may preexist
# in the first upstream root. They belong to the plugin and must survive.
first_install_template_root_safe()
{
    _template_root="$1"
    [ -d "${_template_root}" ] && [ ! -L "${_template_root}" ] || return 69
    for _template_entry in "${_template_root}"/* "${_template_root}"/.[!.]* "${_template_root}"/..?*; do
        [ -e "${_template_entry}" ] || [ -L "${_template_entry}" ] || continue
        case "${_template_entry##*/}" in
            zapret.conf|hostlist.txt|hostlist-exclude.txt)
                [ -f "${_template_entry}" ] && [ ! -L "${_template_entry}" ] || return 69 ;;
            *) return 69 ;;
        esac
    done
}

first_install_templates_equal()
{
    _original_root="$1"
    _published_root="$2"
    first_install_template_root_safe "${_original_root}" || return 69
    [ -d "${_published_root}" ] && [ ! -L "${_published_root}" ] || return 69
    for _template_name in zapret.conf hostlist.txt hostlist-exclude.txt; do
        if [ -f "${_original_root}/${_template_name}" ]; then
            [ -f "${_published_root}/${_template_name}" ] &&
            [ ! -L "${_published_root}/${_template_name}" ] &&
            cmp -s "${_original_root}/${_template_name}" "${_published_root}/${_template_name}" || return 69
        elif [ -e "${_published_root}/${_template_name}" ] ||
             [ -L "${_published_root}/${_template_name}" ]; then
            return 69
        fi
    done
}

# Upstream v1.0.7 Makefile creates these three links after compilation.
# Accept only their exact relative targets inside the checked-out root.
# Never follow unknown, absolute, escaping or linked binary destinations.
first_install_compiler_links_safe()
{
    _links_root="$1"
    [ -d "${_links_root}" ] && [ ! -L "${_links_root}" ] || return 69
    _compiled_links=$("${FIND_BIN}" "${_links_root}" -type l -print) || return 69
    [ -n "${_compiled_links}" ] || return 0
    printf '%s\n' "${_compiled_links}" | while IFS= read -r _compiled_link; do
        [ -n "${_compiled_link}" ] || continue
        case "${_compiled_link}" in
            "${_links_root}/nfq2/dvtws2")
                _compiled_target="../binaries/my/dvtws2"
                _compiled_binary=dvtws2 ;;
            "${_links_root}/ip2net/ip2net")
                _compiled_target="../binaries/my/ip2net"
                _compiled_binary=ip2net ;;
            "${_links_root}/mdig/mdig")
                _compiled_target="../binaries/my/mdig"
                _compiled_binary=mdig ;;
            *) exit 69 ;;
        esac
        [ -L "${_compiled_link}" ] &&
        [ "$(readlink "${_compiled_link}")" = "${_compiled_target}" ] &&
        [ -f "${_links_root}/binaries/my/${_compiled_binary}" ] &&
        [ ! -L "${_links_root}/binaries/my/${_compiled_binary}" ] || exit 69
    done
}

first_install_stage_safe()
{
    [ -d "${FIRST_INSTALL_STAGE}" ] && [ ! -L "${FIRST_INSTALL_STAGE}" ] || return 69
    for _entry in "${FIRST_INSTALL_STAGE}"/* "${FIRST_INSTALL_STAGE}"/.[!.]* "${FIRST_INSTALL_STAGE}"/..?*; do
        [ -e "${_entry}" ] || [ -L "${_entry}" ] || continue
        case "${_entry##*/}" in
            runtime) first_install_compiler_links_safe "${_entry}" || return 69 ;;
            original) first_install_template_root_safe "${_entry}" || return 69 ;;
            *) return 69 ;;
        esac
    done
}
first_install_cleanup_stage()
{
    if [ -e "${FIRST_INSTALL_STAGE}" ] || [ -L "${FIRST_INSTALL_STAGE}" ]; then
        first_install_stage_safe || {
            echo "ERROR: RECOVERY_REQUIRED: unsafe first-install stage preserved" >&2
            return 69
        }
        # A saved original template tree is NOT disposable build output.
        [ ! -e "${FIRST_INSTALL_STAGE}/original" ] &&
        [ ! -L "${FIRST_INSTALL_STAGE}/original" ] || return 69
        rm -rf "${FIRST_INSTALL_STAGE}" || return 1
    fi
}

first_install_validate()
{
    _fresh_root="$1"
    first_install_compiler_links_safe "${_fresh_root}" || return 69
    [ -d "${_fresh_root}" ] && [ ! -L "${_fresh_root}" ] &&
    [ -d "${_fresh_root}/.git" ] && [ ! -L "${_fresh_root}/.git" ] &&
    [ -x "${_fresh_root}/binaries/my/dvtws2" ] && [ -x "${GIT_BIN}" ] || return 69
    _fresh_tag=$("${GIT_BIN}" -C "${_fresh_root}" describe --tags --exact-match HEAD 2>/dev/null) || return 69
    [ "${_fresh_tag}" = "${VERSION}" ] || return 69
    _fresh_head=$("${GIT_BIN}" -C "${_fresh_root}" rev-parse --verify HEAD 2>/dev/null) || return 69
    _fresh_release=$("${GIT_BIN}" -C "${_fresh_root}" rev-parse --verify "refs/tags/${VERSION}^{commit}" 2>/dev/null) || return 69
    printf '%s\n' "${_fresh_head}" | grep -Eq '^[0-9a-f]{40}$' || return 69
    [ "${_fresh_head}" = "${_fresh_release}" ]
}

# Original parent owns the sole first-install intent and active release writer.
# The shared guard below is read-only, and never certifies make on its own.
first_install_read_record()
{
    _fi_root="$1"
    [ -x "${EXTRA_PYTHON}" ] && [ -r "${EXTRA_GUARD}" ] &&
    [ "${SETUP_TRANSACTION_LOCK_OWNER:-0}" = 1 ] &&
    [ "${UPSTREAM_RUNTIME_LIFECYCLE_OWNER:-0}" = 1 ] &&
    [ "${STRATEGY_LAB_LIFECYCLE_OWNER:-0}" = 1 ] &&
    ( : >&9 ) 2>/dev/null || return 69
    ZAPRET_DIR="${_fi_root}" GIT_BIN="${GIT_BIN}" STATE_DIR="${STATE_DIR}" \
    FIRST_INSTALL_ACTIVE_ROOT="${ZAPRET_DIR}" \
    FIRST_INSTALL_STAGE_ROOT="${FIRST_INSTALL_STAGE}" \
    FIRST_INSTALL_ORIGINAL_PRODUCER=1 \
        "${EXTRA_PYTHON}" "${EXTRA_GUARD}" first-install-read-record "${VERSION}"
}
first_install_intent_matches()
{
    [ -f "${FIRST_INSTALL_MARKER}" ] && [ ! -L "${FIRST_INSTALL_MARKER}" ] || return 69
    if [ "${FIRST_INSTALL_BUILT}" = 1 ]; then
        {
            printf 'version=%s\noriginal=%s\nstate=built\n' \
                "${VERSION}" "${FIRST_INSTALL_HAD_TEMPLATE}"
            printf 'commit=%s\nengine_sha256=%s\n' \
                "${FIRST_INSTALL_COMMIT}" "${FIRST_INSTALL_SHA}"
        } | cmp -s "${FIRST_INSTALL_MARKER}" -
    else
        printf 'version=%s\noriginal=%s\n' "${VERSION}" \
            "${FIRST_INSTALL_HAD_TEMPLATE}" | cmp -s "${FIRST_INSTALL_MARKER}" -
    fi
}
first_install_read_intent()
{
    FIRST_INSTALL_BUILT=0
    FIRST_INSTALL_COMMIT=""
    FIRST_INSTALL_SHA=""
    [ -f "${FIRST_INSTALL_MARKER}" ] && [ ! -L "${FIRST_INSTALL_MARKER}" ] || return 69
    _fi_count=$(wc -l < "${FIRST_INSTALL_MARKER}" | tr -d '[:space:]') || return 69
    case "${_fi_count}" in 2|5) ;; *) return 69 ;; esac
    [ "$(sed -n '1p' "${FIRST_INSTALL_MARKER}")" = "version=${VERSION}" ] || return 69
    case "$(sed -n '2p' "${FIRST_INSTALL_MARKER}")" in
        original=0) FIRST_INSTALL_HAD_TEMPLATE=0 ;;
        original=1) FIRST_INSTALL_HAD_TEMPLATE=1 ;;
        *) return 69 ;;
    esac
    if [ "${_fi_count}" = 5 ]; then
        [ "$(sed -n '3p' "${FIRST_INSTALL_MARKER}")" = state=built ] || return 69
        _fi_commit=$(sed -n '4p' "${FIRST_INSTALL_MARKER}") || return 69
        _fi_digest=$(sed -n '5p' "${FIRST_INSTALL_MARKER}") || return 69
        printf '%s\n' "${_fi_commit}" | grep -Eq '^commit=[0-9a-f]{40}$' || return 69
        printf '%s\n' "${_fi_digest}" | grep -Eq '^engine_sha256=[0-9a-f]{64}$' || return 69
        FIRST_INSTALL_COMMIT="${_fi_commit#commit=}"
        FIRST_INSTALL_SHA="${_fi_digest#engine_sha256=}"
        FIRST_INSTALL_BUILT=1
    fi
    first_install_intent_matches
}
first_install_record_matches()
{
    [ "${FIRST_INSTALL_BUILT}" = 1 ] && first_install_intent_matches &&
        first_install_validate "$1" || return 69
    _fi_current=$(first_install_read_record "$1") || return 69
    _fi_expected=$(printf '%s\ncommit=%s\nengine_sha256=%s\n' \
        "${VERSION}" "${FIRST_INSTALL_COMMIT}" "${FIRST_INSTALL_SHA}")
    [ "${_fi_current}" = "${_fi_expected}" ] || return 69
    first_install_intent_matches
}
first_install_seal_built()
{
    # Never called by recovery; only original successful child make reaches it.
    [ "${FIRST_INSTALL_BUILT}" = 0 ] && first_install_intent_matches &&
    [ ! -e "${ACTIVE_RELEASE_FILE}" ] && [ ! -L "${ACTIVE_RELEASE_FILE}" ] &&
        first_install_validate "${FIRST_INSTALL_STAGE}/runtime" || return 69
    _fi_record=$(first_install_read_record "${FIRST_INSTALL_STAGE}/runtime") || return 69
    [ "$(printf '%s\n' "${_fi_record}" | wc -l | tr -d '[:space:]')" = 3 ] || return 69
    _fi_tag=$(printf '%s\n' "${_fi_record}" | sed -n '1p')
    _fi_oid=$(printf '%s\n' "${_fi_record}" | sed -n '2p')
    _fi_hash=$(printf '%s\n' "${_fi_record}" | sed -n '3p')
    [ "${_fi_tag}" = "${VERSION}" ] &&
    printf '%s\n' "${_fi_oid}" | grep -Eq '^commit=[0-9a-f]{40}$' &&
    printf '%s\n' "${_fi_hash}" | grep -Eq '^engine_sha256=[0-9a-f]{64}$' || return 69
    FIRST_INSTALL_COMMIT="${_fi_oid#commit=}"
    FIRST_INSTALL_SHA="${_fi_hash#engine_sha256=}"
    _fi_tmp=$(mktemp "${STATE_DIR}/first-install.intent.XXXXXXXX") || return 69
    if ! {
        printf 'version=%s\noriginal=%s\nstate=built\n' \
            "${VERSION}" "${FIRST_INSTALL_HAD_TEMPLATE}"
        printf 'commit=%s\nengine_sha256=%s\n' \
            "${FIRST_INSTALL_COMMIT}" "${FIRST_INSTALL_SHA}"
    } > "${_fi_tmp}" || ! chmod 0600 "${_fi_tmp}" ||
       ! mv -f "${_fi_tmp}" "${FIRST_INSTALL_MARKER}"; then
        rm -f "${_fi_tmp}"
        return 69
    fi
    sync || return 69
    FIRST_INSTALL_BUILT=1
    first_install_record_matches "${FIRST_INSTALL_STAGE}/runtime"
}
first_install_active_marker_matches()
{
    [ -f "${ACTIVE_RELEASE_FILE}" ] && [ ! -L "${ACTIVE_RELEASE_FILE}" ] || return 69
    if [ "${FIRST_INSTALL_BUILT}" = 1 ]; then
        printf '%s\ncommit=%s\nengine_sha256=%s\n' \
            "${VERSION}" "${FIRST_INSTALL_COMMIT}" "${FIRST_INSTALL_SHA}" |
            cmp -s "${ACTIVE_RELEASE_FILE}" -
    else
        printf '%s\n' "${VERSION}" | cmp -s "${ACTIVE_RELEASE_FILE}" -
    fi
}
first_install_publish_built()
{
    [ "${FIRST_INSTALL_BUILT}" = 1 ] && first_install_stage_safe &&
        first_install_record_matches "${FIRST_INSTALL_STAGE}/runtime" || return 69
    if [ "${FIRST_INSTALL_HAD_TEMPLATE}" -eq 1 ]; then
        if [ -d "${FIRST_INSTALL_STAGE}/original" ] &&
           [ ! -L "${FIRST_INSTALL_STAGE}/original" ]; then
            [ ! -e "${ZAPRET_DIR}" ] && [ ! -L "${ZAPRET_DIR}" ] || return 69
            first_install_templates_equal "${FIRST_INSTALL_STAGE}/original" \
                "${FIRST_INSTALL_STAGE}/runtime" || return 69
        else
            first_install_template_root_safe "${ZAPRET_DIR}" || return 69
            for _fi_name in zapret.conf hostlist.txt hostlist-exclude.txt; do
                _fi_src="${ZAPRET_DIR}/${_fi_name}"
                _fi_dest="${FIRST_INSTALL_STAGE}/runtime/${_fi_name}"
                if [ -f "${_fi_src}" ]; then
                    if [ -e "${_fi_dest}" ] || [ -L "${_fi_dest}" ]; then
                        [ -f "${_fi_dest}" ] && [ ! -L "${_fi_dest}" ] &&
                            cmp -s "${_fi_src}" "${_fi_dest}" || return 69
                    else
                        cp -p "${_fi_src}" "${_fi_dest}" || return 69
                    fi
                elif [ -e "${_fi_dest}" ] || [ -L "${_fi_dest}" ]; then
                    return 69
                fi
            done
            first_install_templates_equal "${ZAPRET_DIR}" \
                "${FIRST_INSTALL_STAGE}/runtime" || return 69
            mv "${ZAPRET_DIR}" "${FIRST_INSTALL_STAGE}/original" || return 69
            first_install_templates_equal "${FIRST_INSTALL_STAGE}/original" \
                "${FIRST_INSTALL_STAGE}/runtime" || return 69
        fi
    else
        [ ! -e "${FIRST_INSTALL_STAGE}/original" ] &&
        [ ! -L "${FIRST_INSTALL_STAGE}/original" ] &&
        [ ! -e "${ZAPRET_DIR}" ] && [ ! -L "${ZAPRET_DIR}" ] || return 69
    fi
    first_install_record_matches "${FIRST_INSTALL_STAGE}/runtime" || return 69
    mv "${FIRST_INSTALL_STAGE}/runtime" "${ZAPRET_DIR}" || {
        echo "ERROR: RECOVERY_REQUIRED: initial runtime promotion failed" >&2
        return 69
    }
    first_install_finish
}
first_install_finish()
{
    first_install_validate "${ZAPRET_DIR}" || {
        echo "ERROR: RECOVERY_REQUIRED: new runtime identity cannot be proven" >&2
        return 69
    }
    case "${FIRST_INSTALL_HAD_TEMPLATE}" in 0|1) ;; *) return 69 ;; esac
    if [ "${FIRST_INSTALL_HAD_TEMPLATE}" -eq 1 ]; then
        if [ -d "${FIRST_INSTALL_STAGE}/original" ] &&
           [ ! -L "${FIRST_INSTALL_STAGE}/original" ]; then
            first_install_templates_equal "${FIRST_INSTALL_STAGE}/original" "${ZAPRET_DIR}" || {
                echo "ERROR: RECOVERY_REQUIRED: original template files differ after setup" >&2
                return 69
            }
        else
            # A previous attempt may have verified and retired the backup,
            # but only AFTER committing the exact active release marker.
            first_install_active_marker_matches || return 69
        fi
    else
        [ ! -e "${FIRST_INSTALL_STAGE}/original" ] &&
        [ ! -L "${FIRST_INSTALL_STAGE}/original" ] || return 69
    fi
    normalize_runtime_permissions || return 69
    if service_state; then
        echo "ERROR: RECOVERY_REQUIRED: unexpected running owner after first setup" >&2
        return 69
    else
        [ "$?" -eq 1 ] || return 69
    fi
    first_install_intent_matches || return 69
    if [ "${FIRST_INSTALL_BUILT}" = 1 ]; then
        first_install_record_matches "${ZAPRET_DIR}" || return 69
    fi
    if [ -e "${ACTIVE_RELEASE_FILE}" ] || [ -L "${ACTIVE_RELEASE_FILE}" ]; then
        first_install_active_marker_matches || return 69
    else
        _fi_marker_mode=legacy
        [ "${FIRST_INSTALL_BUILT}" != 1 ] || _fi_marker_mode=first-bound
        write_active_release "${VERSION}" "${_fi_marker_mode}" || {
            echo "ERROR: RECOVERY_REQUIRED: installed runtime marker not committed" >&2
            return 69
        }
    fi
    first_install_active_marker_matches || return 69
    sync || return 69
    if [ -d "${FIRST_INSTALL_STAGE}/original" ]; then
        first_install_template_root_safe "${FIRST_INSTALL_STAGE}/original" || return 69
        rm -rf "${FIRST_INSTALL_STAGE}/original" || return 69
    fi
    first_install_cleanup_stage || return 69
    rm -f "${FIRST_INSTALL_MARKER}" || return 69
    status_write ready
    refresh_inventory_help_cache
}

install_first_runtime()
{
    [ -n "${VERSION}" ] && release_tag_valid "${VERSION}" || {
        echo "ERROR: select an explicit stable upstream release for initial setup" >&2
        return 64
    }
    [ "${SERVICE_WAS_RUNNING}" -eq 0 ] || return 69
    [ ! -e "${ROLLBACK_DIR}" ] && [ ! -L "${ROLLBACK_DIR}" ] &&
    [ ! -e "${STATE_DIR}/extra-resources/installed.json" ] &&
    [ ! -L "${STATE_DIR}/extra-resources/installed.json" ] &&
    [ ! -e "${STATE_DIR}/extra-resources/transaction" ] &&
    [ ! -L "${STATE_DIR}/extra-resources/transaction" ] || {
        echo "ERROR: RECOVERY_REQUIRED: old rollback or managed resources still exist" >&2
        return 69
    }
    FIRST_INSTALL_BUILT=0
    FIRST_INSTALL_COMMIT=""
    FIRST_INSTALL_SHA=""
    if [ -e "${FIRST_INSTALL_MARKER}" ] || [ -L "${FIRST_INSTALL_MARKER}" ]; then
        first_install_read_intent || return 69
        if [ -e "${ZAPRET_DIR}" ] || [ -L "${ZAPRET_DIR}" ]; then
            if first_install_validate "${ZAPRET_DIR}"; then
                # A verified published old two-line intent stays unbound.
                first_install_finish
                return $?
            fi
            if [ "${FIRST_INSTALL_BUILT}" = 1 ]; then
                first_install_template_root_safe "${ZAPRET_DIR}" || return 69
                first_install_publish_built
                return $?
            fi
            [ "${FIRST_INSTALL_HAD_TEMPLATE}" -eq 1 ] &&
            first_install_template_root_safe "${ZAPRET_DIR}" &&
            [ ! -e "${FIRST_INSTALL_STAGE}/original" ] &&
            [ ! -L "${FIRST_INSTALL_STAGE}/original" ] || return 69
        elif [ "${FIRST_INSTALL_BUILT}" = 1 ]; then
            # Interrupted original build: exact source re-attestation before
            # the existing stage->root promotion; no new make inference.
            first_install_publish_built
            return $?
        elif [ "${FIRST_INSTALL_HAD_TEMPLATE}" -eq 1 ]; then
            first_install_stage_safe || return 69
            first_install_template_root_safe "${FIRST_INSTALL_STAGE}/original" || return 69
            mv "${FIRST_INSTALL_STAGE}/original" "${ZAPRET_DIR}" || return 69
        fi
        first_install_cleanup_stage || return 69
        rm -f "${FIRST_INSTALL_MARKER}" || return 69
    fi

    [ ! -e "${ACTIVE_RELEASE_FILE}" ] && [ ! -L "${ACTIVE_RELEASE_FILE}" ] &&
    [ ! -e "${FIRST_INSTALL_STAGE}" ] && [ ! -L "${FIRST_INSTALL_STAGE}" ] || {
        echo "ERROR: RECOVERY_REQUIRED: initial runtime has unexpected prior state" >&2
        return 69
    }
    FIRST_INSTALL_HAD_TEMPLATE=0
    if [ -e "${ZAPRET_DIR}" ] || [ -L "${ZAPRET_DIR}" ]; then
        first_install_template_root_safe "${ZAPRET_DIR}" || {
            echo "ERROR: RECOVERY_REQUIRED: unknown upstream data, not stock templates" >&2
            return 69
        }
        FIRST_INSTALL_HAD_TEMPLATE=1
    fi

    mkdir -p "${STATE_DIR}" || return 1
    _intent_tmp=$(mktemp "${STATE_DIR}/first-install.intent.XXXXXXXX") || return 1
    if ! {
        printf 'version=%s\n' "${VERSION}"
        printf 'original=%s\n' "${FIRST_INSTALL_HAD_TEMPLATE}"
    } > "${_intent_tmp}" ||
       ! chmod 0600 "${_intent_tmp}" ||
       ! mv -f "${_intent_tmp}" "${FIRST_INSTALL_MARKER}"; then
        rm -f "${_intent_tmp}"
        return 1
    fi
    sync || return 1
    if ! mkdir -m 0700 "${FIRST_INSTALL_STAGE}"; then
        echo "ERROR: RECOVERY_REQUIRED: cannot create private first-install stage" >&2
        status_write failed || true
        return 1
    fi
    status_write installing || return 1
    _fresh_rc=0
    if ZAPRET_DIR="${FIRST_INSTALL_STAGE}/runtime" \
       SETUP_FIRST_INSTALL_DIAGNOSTIC=1 \
       "${SETUP_SCRIPT}" install-under-parent-lock "${VERSION}"; then
        :
    else
        _fresh_rc=$?
    fi
    if [ "${_fresh_rc}" -ne 0 ] ||
       ! first_install_validate "${FIRST_INSTALL_STAGE}/runtime"; then
        _fresh_release_list_failed=0
        if [ "${_fresh_rc}" -eq 69 ] &&
           [ -f "${SETUP_STATUS}" ] && [ ! -L "${SETUP_STATUS}" ] &&
           printf '%s\n' installing 'cause=release-list-unavailable' |
               cmp -s "${SETUP_STATUS}" -; then
            _fresh_release_list_failed=1
        fi
        status_write failed || true
        [ "${_fresh_rc}" -ne 0 ] || _fresh_rc=69
        first_install_cleanup_stage || return 69
        rm -f "${FIRST_INSTALL_MARKER}" || return 69
        if [ "${_fresh_release_list_failed}" -eq 1 ] &&
           [ -f "${SETUP_STATUS}" ] && [ ! -L "${SETUP_STATUS}" ]; then
            # Bind only this qualified terminal failure after cleanup.
            _fresh_failure='failed
cause=release-list-unavailable'
            if [ -n "${SETUP_OPERATION_ID}" ]; then
                _fresh_failure="${_fresh_failure}
operation=${SETUP_OPERATION_ID}"
            fi
            status_write "${_fresh_failure}" || status_write failed || true
        fi
        return "${_fresh_rc}"
    fi
    first_install_stage_safe || {
        status_write failed || true
        echo "ERROR: RECOVERY_REQUIRED: staged upstream tree is unsafe" >&2
        return 69
    }

    # Only original parent after successful child make can mint this intent;
    # durable intent publication precedes EVERY original filesystem rename.
    first_install_seal_built || {
        status_write failed || true
        echo "ERROR: RECOVERY_REQUIRED: original first-install make proof unverified" >&2
        return 69
    }
    if ! first_install_publish_built; then
        status_write failed || true
        return 69
    fi
    return 0
}


install_transaction()
{
    # Mandatory original FD9 protection for the whole transaction, not just
    # the final restart. setup.lock precedes FD9 in the parent dispatcher.
    if [ "${SETUP_TRANSACTION_LOCK_OWNER:-0}" != 1 ] ||
       [ "${UPSTREAM_RUNTIME_LIFECYCLE_OWNER:-0}" != 1 ] ||
       [ "${STRATEGY_LAB_LIFECYCLE_OWNER:-0}" != 1 ] ||
       ! ( : >&9 ) 2>/dev/null; then
        echo "ERROR: upstream install requires setup.lock and inherited native FD9" >&2
        return 75
    fi
    case "${SETUP_OPERATION_ID}" in
        '') ;;
        *[!0123456789abcdef]*) return 64 ;;
        *) [ "${#SETUP_OPERATION_ID}" -eq 32 ] || return 64 ;;
    esac
    # Clear historical detail only inside the original admitted owner.
    if [ -f "${SETUP_STATUS}" ] && [ ! -L "${SETUP_STATUS}" ] &&
       [ "$(head -c 128 "${SETUP_STATUS}" | sed -n '1,2p')" = 'failed
cause=release-list-unavailable' ]; then
        status_write failed || return 1
    fi
    [ -x "${SETUP_SCRIPT}" ] || {
        echo "ERROR: setup backend is unavailable: ${SETUP_SCRIPT}" >&2
        return 1
    }
    [ -x "${SERVICE_SCRIPT}" ] || {
        echo "ERROR: zapret service control is unavailable: ${SERVICE_SCRIPT}" >&2
        return 1
    }
    [ -x "${CONFIGCTL}" ] || {
        echo "ERROR: configctl is unavailable: ${CONFIGCTL}" >&2
        return 1
    }

    if service_state; then
        SERVICE_WAS_RUNNING=1
    else
        _initial_state=$?
        case "${_initial_state}" in
            1)
                SERVICE_WAS_RUNNING=0
                ;;
            *)
                echo "ERROR: zapret service is in an incomplete or unknown state" >&2
                return 1
                ;;
        esac
    fi

    # New runtime without old Git HEAD: do not enter update rollback.
    if [ -e "${FIRST_INSTALL_MARKER}" ] || [ -L "${FIRST_INSTALL_MARKER}" ] ||
       { [ ! -d "${ZAPRET_DIR}/.git" ] &&
         [ ! -e "${ACTIVE_RELEASE_FILE}" ] && [ ! -L "${ACTIVE_RELEASE_FILE}" ]; }; then
        install_first_runtime
        return $?
    fi

    # Validate old tracked/managed bytes and saved strategy references.
    # Unowned Lua/BIN are allowed ONLY with the complete sealed snapshot below.
    backup_evidence preflight-switch HEAD || {
        echo "ERROR: original Git/managed Lua/BIN failed safe preflight" >&2
        return 1
    }

    prepare_rollback || {
        # The only cleanable artifact is this attempt's incomplete snapshot.
        # An older interrupted rollback remains untouched.
        status_write "failed" || true
        echo "ERROR: rollback snapshot could not be prepared; no upstream switch attempted" >&2
        return 1
    }

    # Mark possible mutation durably BEFORE the first chmod/checkout/Stop.
    # Any interrupted snapshot at this phase requires explicit review.
    if ! write_recovery_checkpoint mutating; then
        status_write "failed" || true
        echo "ERROR: durable upstream recovery intent cannot be committed" >&2
        return 1
    fi

    # STOP under the same held native FD9 *before* chmod, pruning, checkout
    # or make. An interrupted Stop leaves the sealed checkpoint for recovery.
    if ! stop_for_upstream_mutation; then
        echo "ERROR: RECOVERY_REQUIRED: native owner could not be stopped safely" >&2
        status_write "failed" || true
        return 1
    fi

    # The selected target SHA is not sealed yet: do not chmod original
    # Lua/BIN before the backend fetch/bind-target boundary. The successful
    # install verifies and normalizes modes after the selected build, and
    # rollback normalizes the restored old runtime only after the safety gate.
    if [ -n "${VERSION}" ]; then
        if ROLLBACK_DIR="${ROLLBACK_DIR}" SETUP_FIRST_INSTALL_DIAGNOSTIC=0 \
           "${SETUP_SCRIPT}" install-under-parent-lock "${VERSION}"; then
            _setup_result=0
        else
            _setup_result=$?
        fi
    else
        if ROLLBACK_DIR="${ROLLBACK_DIR}" SETUP_FIRST_INSTALL_DIAGNOSTIC=0 \
           "${SETUP_SCRIPT}" install-under-parent-lock; then
            _setup_result=0
        else
            _setup_result=$?
        fi
    fi

    if [ "${_setup_result}" -eq 0 ]; then
        # The setup backend must not have started anything while binaries
        # were being rebuilt. Any unexpected running/incomplete owner fails.
        if service_state; then
            echo "ERROR: upstream backend started native service during build" >&2
            rollback_runtime || true
            return 1
        else
            if [ "$?" -ne 1 ]; then
                echo "ERROR: native service ownership changed during upstream build" >&2
                rollback_runtime || true
                return 1
            fi
        fi
        normalize_runtime_permissions || {
            status_write "failed"
            echo "ERROR: installed runtime permissions could not be normalized" >&2
            rollback_runtime || true
            return 1
        }

        extra_resources_upstream_guard verify || {
            status_write "failed"
            echo "ERROR: resource integrity lost after upstream refresh" >&2
            rollback_runtime || true
            return 1
        }

        _installed_release=$("${GIT_BIN}" -C "${ZAPRET_DIR}" describe --tags --exact-match HEAD 2>/dev/null || true)
        if ! release_tag_valid "${_installed_release}"; then
            status_write "failed"
            echo "ERROR: installed runtime does not resolve to a stable release tag" >&2
            rollback_runtime || true
            return 1
        fi

        backup_evidence verify-switch-complete || {
            status_write "failed"
            echo "ERROR: target Git/managed resource set diverged after upstream switch" >&2
            rollback_runtime || true
            return 1
        }
        # No success/backup disposal unless the entire saved rollback corpus
        # (compiled binaries, original untracked bytes, managed manifest)
        # still verifies after the target has been activated.
        backup_evidence verify-evidence "${PREVIOUS_BINARIES}" || {
            status_write "failed"
            echo "ERROR: upstream recovery backup changed during activation" >&2
            rollback_runtime || true
            return 1
        }

        # Actual original child make succeeded; STOPPED, Git target, managed
        # resources and previous rollback evidence were verified above.
        write_active_release "${_installed_release}" bound || {
            status_write "failed"
            echo "ERROR: original build-bound release marker refused publication" >&2
            rollback_runtime || true
            return 1
        }

        # Activation is one native Stop->Start operation under inherited FD9.
        # Do not publish success if the original running/stopped semantics
        # cannot be re-established with the new upstream bytes.
        if ! restore_previous_service_state; then
            echo "ERROR: target upstream native service activation failed" >&2
            status_write "failed" || true
            rollback_runtime || true
            return 1
        fi
        rm -rf "${ROLLBACK_DIR}" || return 1
        refresh_inventory_help_cache
        return 0
    fi

    if rollback_runtime; then
        return "${_setup_result}"
    fi

    status_write "failed"
    echo "ERROR: selected runtime failed and automatic rollback was unsuccessful" >&2
    return 1
}

case "${MODE}" in
    recover-mutating-stopped)
        [ "$#" -eq 1 ] || exit 64
        mkdir -p "${RUN_DIR}"
        [ -x "${LOCKF_BIN}" ] && [ -x "${SERVICE_SCRIPT}" ] || exit 69
        "${LOCKF_BIN}" -s -t 60 "${SETUP_LOCK_FILE}" \
            /usr/bin/env SETUP_TRANSACTION_LOCK_OWNER=1 \
            "${SERVICE_SCRIPT}" upstream-recover-mutating
        ;;
    recover-mutating-under-parent-lock)
        [ "$#" -eq 1 ] || exit 64
        recover_mutating_stopped
        ;;
    recover-prepared)
        [ "$#" -eq 1 ] || exit 64
        mkdir -p "${RUN_DIR}"
        [ -x "${LOCKF_BIN}" ] || exit 69
        "${LOCKF_BIN}" -s -t 30 "${SETUP_LOCK_FILE}" \
            /usr/bin/env SETUP_TRANSACTION_LOCK_OWNER=1 "$0" recover-prepared-under-parent-lock
        ;;
    recover-prepared-under-parent-lock)
        [ "$#" -eq 1 ] && [ "${SETUP_TRANSACTION_LOCK_OWNER:-0}" = 1 ] || exit 75
        recover_prepared
        ;;
    inspect-recovery)
        [ "$#" -eq 1 ] || exit 64
        mkdir -p "${RUN_DIR}"
        [ -x "${LOCKF_BIN}" ] || exit 69
        "${LOCKF_BIN}" -s -t 30 "${SETUP_LOCK_FILE}" \
            /usr/bin/env SETUP_TRANSACTION_LOCK_OWNER=1 "$0" inspect-recovery-under-parent-lock
        ;;
    inspect-recovery-under-parent-lock)
        [ "$#" -eq 1 ] && [ "${SETUP_TRANSACTION_LOCK_OWNER:-0}" = 1 ] || exit 75
        inspect_interrupted_recovery
        ;;
    install)
        [ "$#" -le 2 ] || {
            echo "usage: setup_transaction.sh install [VERSION]" >&2
            exit 64
        }
        if [ -n "${VERSION}" ] && ! release_tag_valid "${VERSION}"; then
            echo "ERROR: invalid release version: ${VERSION}" >&2
            exit 64
        fi
        mkdir -p "${RUN_DIR}"
        [ -x "${LOCKF_BIN}" ] || {
            echo "ERROR: setup lock utility unavailable" >&2
            exit 69
        }
        "${LOCKF_BIN}" -s -t 600 "${SETUP_LOCK_FILE}" \
            /usr/bin/env SETUP_TRANSACTION_LOCK_OWNER=1 \
            "${SERVICE_SCRIPT}" upstream-install "${VERSION}"
        ;;
    install-under-parent-lock)
        # Legacy internal entrypoint cannot acquire FD9 by itself. Refuse
        # direct/bypassed callers rather than mutate files without native lock.
        install_transaction
        ;;
    install-under-native-lock)
        [ "$#" -eq 2 ] || exit 64
        install_transaction
        ;;
    *)
        echo "usage: setup_transaction.sh {install [VERSION]|inspect-recovery|recover-prepared|recover-mutating-stopped}" >&2
        exit 64
        ;;
esac
