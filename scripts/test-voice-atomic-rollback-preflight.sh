#!/bin/sh
# Regression: an absent or untrusted rollback backup must NEVER delete the
# current active release. Uses the real FreeBSD-compatible atomic.sh helpers
# in a temporary directory; no router state or IPFW are touched.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
. "${ROOT}/src/opnsense/scripts/OPNsense/Zapret/backend/atomic.sh"
common_error() { printf '%s\n' "$*" >&2; }
dir=$(mktemp -d /tmp/zapret-voice-rollback.XXXXXX) || exit 1
trap 'rm -rf "${dir}"' EXIT HUP INT TERM
active="${dir}/runtime-v2"
backup="${dir}/backup-runtime"
mkdir -p "${active}"
printf '%s\n' candidate > "${active}/dvtws.args"
assert_candidate() {
    [ -f "${active}/dvtws.args" ] &&
    [ "$(cat "${active}/dvtws.args")" = candidate ] || {
        echo "FAIL: incomplete rollback destroyed active candidate" >&2
        exit 1
    }
}
if atomic_restore_tree "${active}" "${dir}/absent-backup" 2>/dev/null; then
    echo "FAIL: missing backup was accepted" >&2
    exit 1
fi
assert_candidate

mkdir -p "${dir}/original"
printf '%s\n' original > "${dir}/original/dvtws.args"
ln -s "${dir}/original" "${backup}"
if atomic_restore_tree "${active}" "${backup}" 2>/dev/null; then
    echo "FAIL: symlinked rollback backup was accepted" >&2
    exit 1
fi
assert_candidate
[ -f "${dir}/original/dvtws.args" ] || {
    echo "FAIL: symlinked backup target was modified" >&2
    exit 1
}
rm "${backup}"
mkdir "${backup}"
cp "${dir}/original/dvtws.args" "${backup}/dvtws.args"

# Simulate the failure of the critical backup -> active rename AFTER the
# current candidate has been parked. This must not strand or delete either.
if (
    mv() {
        if [ "$1" = "${backup}" ] && [ "$2" = "${active}" ]; then
            return 1
        fi
        command mv "$@"
    }
    atomic_restore_tree "${active}" "${backup}" 2>/dev/null
); then
    echo "FAIL: deliberately failed backup move unexpectedly succeeded" >&2
    exit 1
fi
assert_candidate
[ -f "${backup}/dvtws.args" ] || {
    echo "FAIL: backup was lost on failed rename" >&2
    exit 1
}
[ ! -e "${active}.rollback-old.$$" ] || {
    echo "FAIL: candidate remained stranded in rollback parking path" >&2
    exit 1
}

# A failed backup move can have changed the destination before reporting
# failure. Never move the parked candidate into an existing directory (mv
# would nest it there), or follow a newly appeared symlink. Retain all images.
for outcome in renamed foreign-directory dangling-symlink; do
    fault_root="${dir}/uncertain-${outcome}"
    fault_active="${fault_root}/runtime-v2"
    fault_backup="${fault_root}/backup-runtime"
    fault_park="${fault_active}.rollback-old.$$"
    mkdir -p "${fault_active}" "${fault_backup}"
    printf '%s\n' candidate > "${fault_active}/owner"
    printf '%s\n' original > "${fault_backup}/owner"
    if (
        mv() {
            if [ "$1" = "${fault_backup}" ] && [ "$2" = "${fault_active}" ]; then
                case "${outcome}" in
                    renamed) command mv "$@" || exit 91 ;;
                    foreign-directory)
                        mkdir "${fault_active}" || exit 92
                        printf '%s\n' foreign > "${fault_active}/owner" || exit 93 ;;
                    dangling-symlink)
                        ln -s "${fault_root}/missing" "${fault_active}" || exit 94 ;;
                esac
                return 1
            fi
            command mv "$@"
        }
        atomic_restore_tree "${fault_active}" "${fault_backup}" 2>/dev/null
    ); then
        echo "FAIL: uncertain backup move reported success: ${outcome}" >&2; exit 1
    fi
    [ -f "${fault_park}/owner" ] &&
    [ "$(cat "${fault_park}/owner")" = candidate ] || {
        echo "FAIL: uncertain backup move did not preserve parked candidate: ${outcome}" >&2; exit 1
    }
    case "${outcome}" in
        renamed)
            [ "$(cat "${fault_active}/owner")" = original ] &&
            [ ! -e "${fault_backup}" ] &&
            [ ! -e "${fault_active}/$(basename "${fault_park}")" ] || exit 1 ;;
        foreign-directory)
            [ "$(cat "${fault_active}/owner")" = foreign ] &&
            [ "$(cat "${fault_backup}/owner")" = original ] &&
            [ ! -e "${fault_active}/$(basename "${fault_park}")" ] || exit 1 ;;
        dangling-symlink)
            [ -L "${fault_active}" ] &&
            [ "$(readlink "${fault_active}")" = "${fault_root}/missing" ] &&
            [ "$(cat "${fault_backup}/owner")" = original ] || exit 1 ;;
    esac
    echo "PASS: uncertain backup move preserves all available images: ${outcome}"
done

# An unknown pre-existing parked release must not be erased or overwritten.
park="${active}.rollback-old.$$"
mkdir "${park}"
printf '%s\n' sentinel > "${park}/keep"
if atomic_restore_tree "${active}" "${backup}" 2>/dev/null; then
    echo "FAIL: conflicting parked runtime was overwritten" >&2
    exit 1
fi
assert_candidate
[ "$(cat "${park}/keep")" = sentinel ] || {
    echo "FAIL: parked unknown runtime was modified" >&2
    exit 1
}
rm -rf "${park}"

# A crash leftover from another process and an old literal-$ park
# must not block PID-scoped rollback or be modified.
literal_park="${active}.rollback-old.$"
mkdir "${literal_park}"
printf '%s\n' old-literal-park > "${literal_park}/keep"
old_park="${active}.rollback-old.999999999"
mkdir "${old_park}"
printf '%s\n' abandoned > "${old_park}/keep"

atomic_restore_tree "${active}" "${backup}" || {
    echo "FAIL: valid saved runtime failed to restore" >&2
    exit 1
}
[ "$(cat "${active}/dvtws.args")" = original ] || {
    echo "FAIL: valid rollback returned incorrect runtime" >&2
    exit 1
}
[ "$(cat "${literal_park}/keep")" = old-literal-park ] || {
    echo "FAIL: old fixed-dollar park was modified or blocked rollback" >&2
    exit 1
}
[ "$(cat "${old_park}/keep")" = abandoned ] || {
    echo "FAIL: stale foreign park path was overwritten or deleted" >&2
    exit 1
}
[ ! -e "${active}.rollback-old.$$" ] || {
    echo "FAIL: successful rollback left a current-process parking tree" >&2
    exit 1
}
[ ! -e "${backup}" ] || {
    echo "FAIL: restore left old backup behind" >&2
    exit 1
}

# Existing staging/park/backup paths can be crash evidence after PID reuse.
# Verify the real installer refuses without invoking pax/copy.
source="${dir}/install-source"
destination="${dir}/install-destination"
backup_root="${dir}/install-backup-root"
mkdir -p "${source}" "${destination}" "${backup_root}"
printf '%s\n' proposed > "${source}/dvtws.args"
printf '%s\n' installed > "${destination}/dvtws.args"
assert_install_intact() {
    [ "$(cat "${source}/dvtws.args")" = proposed ] &&
    [ "$(cat "${destination}/dvtws.args")" = installed ] || {
        echo "FAIL: atomic install conflict changed source or active runtime" >&2
        exit 1
    }
}
stage="${dir}/.install-destination.stage.$$"
old="${dir}/.install-destination.old.$$"
mkdir "${stage}"
printf '%s\n' crash > "${stage}/keep"
if atomic_install_tree "${source}" "${destination}" "${backup_root}" 2>/dev/null; then
    echo "FAIL: existing staging directory accepted" >&2; exit 1
fi
assert_install_intact
[ "$(cat "${stage}/keep")" = crash ] || {
    echo "FAIL: staging crash evidence deleted" >&2; exit 1
}
rm -rf "${stage}"
mkdir "${old}"
printf '%s\n' crash > "${old}/keep"
if atomic_install_tree "${source}" "${destination}" "${backup_root}" 2>/dev/null; then
    echo "FAIL: parked previous runtime accepted" >&2; exit 1
fi
assert_install_intact
[ "$(cat "${old}/keep")" = crash ] || {
    echo "FAIL: previous runtime crash evidence deleted" >&2; exit 1
}
rm -rf "${old}"
# Freeze date only in this subshell so expected backup collision is exact.
if (
    date() { echo 20300101-000000; }
    occupied="${backup_root}/install-destination-20300101-000000-$$"
    mkdir "${occupied}"
    printf '%s\n' foreign > "${occupied}/keep"
    if atomic_install_tree "${source}" "${destination}" "${backup_root}" 2>/dev/null; then
        echo "FAIL: pre-existing backup name was accepted" >&2; exit 1
    fi
    [ "$(cat "${occupied}/keep")" = foreign ]
); then :; else
    echo "FAIL: backup collision evidence was overwritten" >&2; exit 1
fi
assert_install_intact


# Actual production atomic_install_tree with an injected portable copy;
# simulates abrupt process exit between its real mv(1) calls. No generic
# timestamp/PID scan can match these durable shared-operation paths.
tid=11111111111111111111111111111111
tnew="${dir}/tag-new"; tactive="${dir}/tag-active"; tbacks="${dir}/tag-backups"
mkdir -p "$tnew" "$tactive" "$tbacks"
echo new-release > "$tnew/owner"
echo old-release > "$tactive/owner"
tagstage="${dir}/.tag-active.stage.$tid"
tagpark="${dir}/.tag-active.old.$tid"
tagbackup="$tbacks/tag-active-$tid"
if atomic_install_tree "$tnew" "$tactive" "$tbacks" "BADTOKEN" 2>/dev/null; then
    echo "FAIL: untrusted operation ID was accepted" >&2; exit 1
fi
[ "$(cat "$tactive/owner")" = old-release ] || exit 1
# Crash after active -> .old.ID but before .old.ID -> backup.
if (
    atomic_copy_tree() { mkdir -p "$2" && cp -R "$1/." "$2/"; }
    mv() {
        if [ "$1" = "$tagpark" ] && [ "$2" = "$tagbackup" ]; then exit 81; fi
        command mv "$@"
    }
    atomic_install_tree "$tnew" "$tactive" "$tbacks" "$tid"
); then
    echo "FAIL: injected first interrupted rename returned success" >&2; exit 1
fi
[ ! -e "$tactive" ] &&
[ "$(cat "$tagstage/owner")" = new-release ] &&
[ "$(cat "$tagpark/owner")" = old-release ] &&
[ ! -e "$tagbackup" ] || {
    echo "FAIL: operation-ID park window was not preserved" >&2; exit 1
}
# New invocation with the SAME identity must refuse and preserve evidence.
if atomic_install_tree "$tnew" "$tactive" "$tbacks" "$tid" 2>/dev/null; then
    echo "FAIL: same-ID replay overwrote interrupted rename evidence" >&2; exit 1
fi
[ "$(cat "$tagpark/owner")" = old-release ] || exit 1
# Separate, independent injected crash after .old.ID -> backup.
rm -rf "$tagstage"
mv "$tagpark" "$tactive"
if (
    atomic_copy_tree() { mkdir -p "$2" && cp -R "$1/." "$2/"; }
    mv() {
        if [ "$1" = "$tagstage" ] && [ "$2" = "$tactive" ]; then exit 82; fi
        command mv "$@"
    }
    atomic_install_tree "$tnew" "$tactive" "$tbacks" "$tid"
); then
    echo "FAIL: injected final interrupted rename returned success" >&2; exit 1
fi
[ ! -e "$tactive" ] &&
[ ! -e "$tagpark" ] &&
[ "$(cat "$tagstage/owner")" = new-release ] &&
[ "$(cat "$tagbackup/owner")" = old-release ] || {
    echo "FAIL: operation-ID backup window was not preserved" >&2; exit 1
}
echo "PASS: deterministic shared Apply ID retains both exact interrupted-rename witnesses"

# Nonzero move status does not establish that the rename did not happen.
# Retain the actual directory layout if an activation destination is occupied.
for outcome in renamed foreign-directory dangling-symlink backup-renamed activation-not-moved backup-not-moved; do
    fault_root="${dir}/install-uncertain-${outcome}"
    fault_source="${fault_root}/source"
    fault_active="${fault_root}/active"
    fault_backups="${fault_root}/backups"
    fault_stage="${fault_root}/.active.stage.${tid}"
    fault_park="${fault_root}/.active.old.${tid}"
    fault_backup="${fault_backups}/active-${tid}"
    mkdir -p "${fault_source}" "${fault_active}" "${fault_backups}"
    printf '%s\n' proposed > "${fault_source}/owner"
    printf '%s\n' original > "${fault_active}/owner"
    if (
        atomic_copy_tree() { mkdir -p "$2" && cp -R "$1/." "$2/"; }
        mv() {
            if [ "$1" = "${fault_park}" ] && [ "$2" = "${fault_backup}" ]; then
                case "${outcome}" in
                    backup-renamed) command mv "$@" || exit 91; return 1 ;;
                    backup-not-moved) return 1 ;;
                esac
            fi
            if [ "$1" = "${fault_stage}" ] && [ "$2" = "${fault_active}" ]; then
                case "${outcome}" in
                    renamed) command mv "$@" || exit 92 ;;
                    foreign-directory)
                        mkdir "${fault_active}" || exit 93
                        printf '%s\n' foreign > "${fault_active}/owner" || exit 94 ;;
                    dangling-symlink)
                        ln -s "${fault_root}/missing" "${fault_active}" || exit 95 ;;
                    activation-not-moved) : ;;
                    *) exit 96 ;;
                esac
                return 1
            fi
            command mv "$@"
        }
        atomic_install_tree "${fault_source}" "${fault_active}" "${fault_backups}" "${tid}" 2>/dev/null
    ); then
        echo "FAIL: uncertain install move reported success: ${outcome}" >&2; exit 1
    fi
    [ "$(cat "${fault_source}/owner")" = proposed ] || exit 1
    case "${outcome}" in
        activation-not-moved|backup-not-moved)
            [ "$(cat "${fault_active}/owner")" = original ] &&
            [ ! -e "${fault_stage}" ] && [ ! -e "${fault_park}" ] &&
            [ ! -e "${fault_backup}" ] || exit 1
            echo "PASS: ordinary failed install move retains original: ${outcome}"
            continue ;;
    esac
    [ -f "${fault_backup}/owner" ] &&
    [ "$(cat "${fault_backup}/owner")" = original ] &&
    [ ! -e "${fault_active}/$(basename "${fault_backup}")" ] || {
        echo "FAIL: uncertain install did not preserve original backup: ${outcome}" >&2; exit 1
    }
    case "${outcome}" in
        renamed)
            [ "$(cat "${fault_active}/owner")" = proposed ] &&
            [ ! -e "${fault_stage}" ] || exit 1 ;;
        foreign-directory)
            [ "$(cat "${fault_active}/owner")" = foreign ] &&
            [ "$(cat "${fault_stage}/owner")" = proposed ] || exit 1 ;;
        dangling-symlink)
            [ -L "${fault_active}" ] &&
            [ "$(readlink "${fault_active}")" = "${fault_root}/missing" ] &&
            [ "$(cat "${fault_stage}/owner")" = proposed ] || exit 1 ;;
        backup-renamed)
            [ ! -e "${fault_active}" ] && [ ! -e "${fault_park}" ] &&
            [ "$(cat "${fault_stage}/owner")" = proposed ] || exit 1 ;;
    esac
    echo "PASS: uncertain install preserves all available images: ${outcome}"
done

# Positive control: normal successful install still replaces the active
# image, preserves the separate backup and leaves the source untouched.
control="${dir}/install-success"
mkdir -p "${control}/source" "${control}/active" "${control}/backups"
printf '%s\n' proposed > "${control}/source/owner"
printf '%s\n' original > "${control}/active/owner"
reported=$(
    atomic_copy_tree() { mkdir -p "$2" && cp -R "$1/." "$2/"; }
    atomic_install_tree "${control}/source" "${control}/active" "${control}/backups" "${tid}"
) || exit 1
[ "${reported}" = "${control}/backups/active-${tid}" ] &&
[ "$(cat "${control}/active/owner")" = proposed ] &&
[ "$(cat "${control}/source/owner")" = proposed ] &&
[ "$(cat "${reported}/owner")" = original ] &&
[ ! -e "${control}/.active.stage.${tid}" ] &&
[ ! -e "${control}/.active.old.${tid}" ] || exit 1
echo "PASS: normal install returns separate original backup"

echo "PASS: atomic rollback and install preserve unknown crash artifacts"
