#!/bin/sh

# Public API:
#
#   atomic_install_tree SOURCE_DIR DEST_DIR BACKUP_ROOT [OPERATION_ID]
#
# OPERATION_ID is an optional sealed shared-Apply identifier (32 lowercase
# hexadecimal chars). It makes the crash window's stage, parked previous and
# backup names deterministic from the already durable common operation.
# Legacy/normal boot calls use the historical PID/timestamp layout.
#
# Installs an already validated directory tree as one unit.
#
# Guarantees:
#   - SOURCE_DIR is never modified.
#   - DEST_DIR is replaced only after a complete staging copy is ready.
#   - Existing DEST_DIR is moved to a timestamped backup first.
#   - If final activation fails, the previous DEST_DIR is restored.
#   - The function prints the created backup path to stdout, or an empty line
#     when DEST_DIR did not previously exist.
#
# Requirement:
#   staging and destination must be on the same filesystem so rename(2) is
#   atomic. The staging directory is therefore created beside DEST_DIR.

atomic_validate_path()
{
    _atomic_validate_path_value="$1"
    _atomic_validate_path_label="$2"

    case "${_atomic_validate_path_value}" in
        /*) ;;
        *)
            common_error "${_atomic_validate_path_label} must be an absolute path: ${_atomic_validate_path_value}"
            return 1
            ;;
    esac

    case "${_atomic_validate_path_value}" in
        /|/usr|/usr/local|/var|/tmp|/root)
            common_error "refusing unsafe ${_atomic_validate_path_label}: ${_atomic_validate_path_value}"
            return 1
            ;;
    esac
}

atomic_copy_tree()
{
    _atomic_copy_source="$1"
    _atomic_copy_destination="$2"

    mkdir -p "${_atomic_copy_destination}" || return 1

    # pax is part of the FreeBSD base system and preserves modes, symlinks,
    # timestamps, and directory structure without depending on GNU options.
    (
        cd "${_atomic_copy_source}" &&
        pax -rw -pe . "${_atomic_copy_destination}"
    )
}

atomic_verify_tree()
{
    _atomic_verify_source="$1"
    _atomic_verify_destination="$2"

    # Compare a stable manifest containing relative path, type, mode, and size.
    # File contents are then checked with cmp. This avoids relying on non-base
    # checksum implementations or GNU-specific find features.
    _atomic_verify_source_manifest=$(mktemp /tmp/zapret-atomic-src.XXXXXX) ||
        return 1
    _atomic_verify_destination_manifest=$(mktemp /tmp/zapret-atomic-dst.XXXXXX) ||
        {
            rm -f "${_atomic_verify_source_manifest}"
            return 1
        }

    (
        cd "${_atomic_verify_source}" &&
        find . -print | sort |
        while IFS= read -r _atomic_verify_item; do
            if [ -L "${_atomic_verify_item}" ]; then
                printf 'L %s %s\n' \
                    "${_atomic_verify_item}" \
                    "$(readlink "${_atomic_verify_item}")"
            elif [ -d "${_atomic_verify_item}" ]; then
                printf 'D %s\n' "${_atomic_verify_item}"
            elif [ -f "${_atomic_verify_item}" ]; then
                printf 'F %s %s\n' \
                    "${_atomic_verify_item}" \
                    "$(wc -c < "${_atomic_verify_item}" | tr -d ' ')"
            else
                printf 'O %s\n' "${_atomic_verify_item}"
            fi
        done
    ) > "${_atomic_verify_source_manifest}" || {
        rm -f \
            "${_atomic_verify_source_manifest}" \
            "${_atomic_verify_destination_manifest}"
        return 1
    }

    (
        cd "${_atomic_verify_destination}" &&
        find . -print | sort |
        while IFS= read -r _atomic_verify_item; do
            if [ -L "${_atomic_verify_item}" ]; then
                printf 'L %s %s\n' \
                    "${_atomic_verify_item}" \
                    "$(readlink "${_atomic_verify_item}")"
            elif [ -d "${_atomic_verify_item}" ]; then
                printf 'D %s\n' "${_atomic_verify_item}"
            elif [ -f "${_atomic_verify_item}" ]; then
                printf 'F %s %s\n' \
                    "${_atomic_verify_item}" \
                    "$(wc -c < "${_atomic_verify_item}" | tr -d ' ')"
            else
                printf 'O %s\n' "${_atomic_verify_item}"
            fi
        done
    ) > "${_atomic_verify_destination_manifest}" || {
        rm -f \
            "${_atomic_verify_source_manifest}" \
            "${_atomic_verify_destination_manifest}"
        return 1
    }

    cmp -s \
        "${_atomic_verify_source_manifest}" \
        "${_atomic_verify_destination_manifest}" || {
            rm -f \
                "${_atomic_verify_source_manifest}" \
                "${_atomic_verify_destination_manifest}"
            common_error "staging tree manifest does not match source"
            return 1
        }

    rm -f \
        "${_atomic_verify_source_manifest}" \
        "${_atomic_verify_destination_manifest}"

    (
        cd "${_atomic_verify_source}" &&
        find . -type f -print | sort |
        while IFS= read -r _atomic_verify_file; do
            cmp -s \
                "${_atomic_verify_source}/${_atomic_verify_file#./}" \
                "${_atomic_verify_destination}/${_atomic_verify_file#./}" ||
                exit 1
        done
    ) || {
        common_error "staging tree file contents do not match source"
        return 1
    }
}

atomic_remove_tree()
{
    _atomic_remove_path="$1"

    [ -e "${_atomic_remove_path}" ] || [ -L "${_atomic_remove_path}" ] ||
        return 0

    rm -rf "${_atomic_remove_path}"
}

atomic_install_tree()
{
    [ "$#" -eq 3 ] || [ "$#" -eq 4 ] || return 64
    _atomic_install_token=
    if [ "$#" -eq 4 ]; then
        _atomic_install_token="$4"
        case "$_atomic_install_token" in
            ""|*[!a-f0-9]*) return 64 ;;
        esac
        [ "${#_atomic_install_token}" -eq 32 ] || return 64
    fi
    _atomic_install_source="$1"
    _atomic_install_destination="$2"
    _atomic_install_backup_root="$3"

    atomic_validate_path \
        "${_atomic_install_source}" "source directory" || return 1
    atomic_validate_path \
        "${_atomic_install_destination}" "destination directory" || return 1
    atomic_validate_path \
        "${_atomic_install_backup_root}" "backup root" || return 1

    [ -d "${_atomic_install_source}" ] || {
        common_error "source directory does not exist: ${_atomic_install_source}"
        return 1
    }

    _atomic_install_parent=$(dirname "${_atomic_install_destination}")
    _atomic_install_name=$(basename "${_atomic_install_destination}")
    _atomic_install_stamp=$(date +%Y%m%d-%H%M%S)
    if [ -n "$_atomic_install_token" ]; then
        _atomic_install_stage="${_atomic_install_parent}/.${_atomic_install_name}.stage.${_atomic_install_token}"
        _atomic_install_old="${_atomic_install_parent}/.${_atomic_install_name}.old.${_atomic_install_token}"
        _atomic_install_backup_name="${_atomic_install_name}-${_atomic_install_token}"
    else
        _atomic_install_stage="${_atomic_install_parent}/.${_atomic_install_name}.stage.$$"
        _atomic_install_old="${_atomic_install_parent}/.${_atomic_install_name}.old.$$"
        _atomic_install_backup_name="${_atomic_install_name}-${_atomic_install_stamp}-$$"
    fi
    _atomic_install_backup=""

    mkdir -p "${_atomic_install_parent}" "${_atomic_install_backup_root}" ||
        return 1

    # A prior interrupted install, or a reused PID, may leave the only
    # known-good release here. Never remove unknown crash evidence.
    for _atomic_install_reserved in "${_atomic_install_stage}" "${_atomic_install_old}"; do
        if [ -e "${_atomic_install_reserved}" ] ||
           [ -L "${_atomic_install_reserved}" ]; then
            common_error "atomic install: existing stage/park path requires review"
            return 1
        fi
    done
    # mv into a pre-existing directory would nest the active release and
    # silently lose backup ownership. Refuse name collisions before copy.
    if [ -e "${_atomic_install_destination}" ] ||
       [ -L "${_atomic_install_destination}" ]; then
        _atomic_install_backup="${_atomic_install_backup_root}/${_atomic_install_backup_name}"
        if [ -e "${_atomic_install_backup}" ] ||
           [ -L "${_atomic_install_backup}" ]; then
            common_error "atomic install: existing backup path requires review"
            return 1
        fi
    fi

    atomic_copy_tree \
        "${_atomic_install_source}" \
        "${_atomic_install_stage}" || {
            atomic_remove_tree "${_atomic_install_stage}"
            common_error "cannot create staging tree"
            return 1
        }

    atomic_verify_tree \
        "${_atomic_install_source}" \
        "${_atomic_install_stage}" || {
            atomic_remove_tree "${_atomic_install_stage}"
            return 1
        }

    if [ -e "${_atomic_install_destination}" ] ||
       [ -L "${_atomic_install_destination}" ]; then
        # Destination is moved only to the preflighted absent backup name.
        mv \
            "${_atomic_install_destination}" \
            "${_atomic_install_old}" || {
                atomic_remove_tree "${_atomic_install_stage}"
                common_error "cannot move current destination aside"
                return 1
            }

        if ! mv \
            "${_atomic_install_old}" \
            "${_atomic_install_backup}"; then
            # A failed response may follow a completed or partial move.
            # Keep all observed images rather than guessing which is valid.
            if [ -e "${_atomic_install_backup}" ] ||
               [ -L "${_atomic_install_backup}" ] ||
               [ -e "${_atomic_install_destination}" ] ||
               [ -L "${_atomic_install_destination}" ]; then
                common_error "backup move outcome uncertain; existing trees preserved"
                return 1
            fi
            mv \
                "${_atomic_install_old}" \
                "${_atomic_install_destination}" 2>/dev/null || true
            atomic_remove_tree "${_atomic_install_stage}"
            common_error "cannot create backup of current destination"
            return 1
        fi
    fi

    if ! mv \
        "${_atomic_install_stage}" \
        "${_atomic_install_destination}"; then
        # Never move a backup into an occupied destination after an
        # uncertain activation response. Retain the stage and backup.
        if [ -e "${_atomic_install_destination}" ] ||
           [ -L "${_atomic_install_destination}" ]; then
            common_error "activation move outcome uncertain; existing trees preserved"
            return 1
        fi
        atomic_remove_tree "${_atomic_install_stage}"

        if [ -n "${_atomic_install_backup}" ] &&
           [ -e "${_atomic_install_backup}" ]; then
            mv \
                "${_atomic_install_backup}" \
                "${_atomic_install_destination}" 2>/dev/null || {
                    common_error "activation failed and rollback also failed"
                    return 1
                }
        fi

        common_error "cannot activate staged tree"
        return 1
    fi

    printf '%s\n' "${_atomic_install_backup}"
}

# Resume only a complete, already verified operation-ID atomic rename gap.
# This is part of the original atomic installer, not a second service executor.
# Caller owns original FD9/Config/P2 and twice attests BOTH complete sealed
# generations, the exact stage/park/backup and a fully inert kernel.
# Never remove an incomplete tree, recreate a stage, or guess a predecessor.
atomic_resume_tree()
{
    [ "$#" -eq 6 ] || return 64
    _atomic_resume_source="$1"
    _atomic_resume_old_source="$2"
    _atomic_resume_destination="$3"
    _atomic_resume_backup_root="$4"
    _atomic_resume_token="$5"
    _atomic_resume_layout="$6"
    case "$_atomic_resume_token" in
        ""|*[!a-f0-9]*) return 64 ;;
    esac
    [ "${#_atomic_resume_token}" -eq 32 ] || return 64
    case "$_atomic_resume_layout" in
        staged|parked|backed-up) ;;
        *) return 64 ;;
    esac
    atomic_validate_path "$_atomic_resume_source" "new source" || return 1
    atomic_validate_path "$_atomic_resume_old_source" "old source" || return 1
    atomic_validate_path "$_atomic_resume_destination" "destination" || return 1
    atomic_validate_path "$_atomic_resume_backup_root" "backup root" || return 1
    _atomic_resume_parent=$(dirname "$_atomic_resume_destination")
    _atomic_resume_name=$(basename "$_atomic_resume_destination")
    _atomic_resume_stage="$_atomic_resume_parent/.$_atomic_resume_name.stage.$_atomic_resume_token"
    _atomic_resume_park="$_atomic_resume_parent/.$_atomic_resume_name.old.$_atomic_resume_token"
    _atomic_resume_backup="$_atomic_resume_backup_root/$_atomic_resume_name-$_atomic_resume_token"

    # No pre-existing link can be followed or replaced, and no foreign
    # directory can be nested by mv(1). Original storage/owner validation
    # remains the enclosing Python witness.
    [ -d "$_atomic_resume_parent" ] && [ ! -L "$_atomic_resume_parent" ] ||
        return 1
    [ -d "$_atomic_resume_backup_root" ] &&
        [ ! -L "$_atomic_resume_backup_root" ] || return 1
    [ -d "$_atomic_resume_stage" ] && [ ! -L "$_atomic_resume_stage" ] ||
        return 1
    atomic_verify_tree "$_atomic_resume_source" "$_atomic_resume_stage" ||
        return 1
    case "$_atomic_resume_layout" in
        staged)
            [ -d "$_atomic_resume_destination" ] &&
                [ ! -L "$_atomic_resume_destination" ] &&
                [ ! -e "$_atomic_resume_park" ] &&
                [ ! -L "$_atomic_resume_park" ] &&
                [ ! -e "$_atomic_resume_backup" ] &&
                [ ! -L "$_atomic_resume_backup" ] || return 1
            atomic_verify_tree "$_atomic_resume_old_source" "$_atomic_resume_destination" ||
                return 1
            ;;
        parked)
            [ ! -e "$_atomic_resume_destination" ] &&
                [ ! -L "$_atomic_resume_destination" ] &&
                [ -d "$_atomic_resume_park" ] &&
                [ ! -L "$_atomic_resume_park" ] &&
                [ ! -e "$_atomic_resume_backup" ] &&
                [ ! -L "$_atomic_resume_backup" ] || return 1
            atomic_verify_tree "$_atomic_resume_old_source" "$_atomic_resume_park" ||
                return 1
            ;;
        backed-up)
            [ ! -e "$_atomic_resume_destination" ] &&
                [ ! -L "$_atomic_resume_destination" ] &&
                [ ! -e "$_atomic_resume_park" ] &&
                [ ! -L "$_atomic_resume_park" ] &&
                [ -d "$_atomic_resume_backup" ] &&
                [ ! -L "$_atomic_resume_backup" ] || return 1
            atomic_verify_tree "$_atomic_resume_old_source" "$_atomic_resume_backup" ||
                return 1
            ;;
    esac
    if [ "$_atomic_resume_layout" = staged ]; then
        mv "$_atomic_resume_destination" "$_atomic_resume_park" || return 1
    fi
    if [ "$_atomic_resume_layout" != backed-up ]; then
        # An interrupted move leaves the exact old tree in its original
        # park or backup path, allowing another fully attested recovery.
        mv "$_atomic_resume_park" "$_atomic_resume_backup" || return 1
    fi
    mv "$_atomic_resume_stage" "$_atomic_resume_destination" || return 1
    printf '%s\n' "$_atomic_resume_backup"
}

# Restore the previous destination after a post-activation failure.
atomic_restore_tree()
{
    _atomic_restore_destination="$1"
    _atomic_restore_backup="$2"

    atomic_validate_path \
        "${_atomic_restore_destination}" "destination directory" || return 1

    # Validate the previous tree BEFORE touching the currently active tree.
    # A missing, unsafe or symlinked backup must never make rollback destroy
    # the only remaining dvtws2 candidate. This is especially important for
    # interrupted full-system Voice/Strategies handoffs.
    if [ -n "${_atomic_restore_backup}" ]; then
        atomic_validate_path \
            "${_atomic_restore_backup}" "rollback backup" || return 1
        if [ -L "${_atomic_restore_backup}" ] ||
           [ ! -d "${_atomic_restore_backup}" ]; then
            common_error "atomic rollback backup is missing or unsafe: ${_atomic_restore_backup}"
            return 1
        fi
    fi

    # When a previous release is available, park the current candidate
    # rather than deleting it. If the second move fails after a successful
    # first move, we can put the candidate back. Refuse a pre-existing park
    # path instead of erasing unknown data from an interrupted recovery.
    if [ -n "${_atomic_restore_backup}" ]; then
        _atomic_restore_park="${_atomic_restore_destination}.rollback-old.$$"
        if [ -e "${_atomic_restore_park}" ] ||
           [ -L "${_atomic_restore_park}" ]; then
            common_error "unexpected parked atomic rollback tree; manual review required"
            return 1
        fi
        _atomic_restore_parked=0
        if [ -e "${_atomic_restore_destination}" ] ||
           [ -L "${_atomic_restore_destination}" ]; then
            mv "${_atomic_restore_destination}" "${_atomic_restore_park}" || {
                common_error "cannot park current runtime before rollback"
                return 1
            }
            _atomic_restore_parked=1
        fi
        if ! mv "${_atomic_restore_backup}" "${_atomic_restore_destination}"; then
            # A nonzero reply does not prove that the destination is absent:
            # the move may have completed or left an unexpected object. Do
            # not nest the parked candidate inside a restored/foreign tree or
            # overwrite a link. Preserve the observed layout for review.
            if [ -e "${_atomic_restore_destination}" ] ||
               [ -L "${_atomic_restore_destination}" ]; then
                common_error "rollback backup move outcome uncertain; existing destination and parked tree preserved"
                return 1
            fi
            if [ "${_atomic_restore_parked}" = 1 ]; then
                mv "${_atomic_restore_park}" "${_atomic_restore_destination}" || {
                    common_error "rollback failed and candidate restore also failed; parked tree preserved"
                    return 1
                }
            fi
            common_error "cannot restore atomic rollback backup; candidate retained"
            return 1
        fi
        if [ "${_atomic_restore_parked}" = 1 ]; then
            atomic_remove_tree "${_atomic_restore_park}" || {
                common_error "rollback restored but parked candidate cleanup failed"
                return 1
            }
        fi
    else
        # No previous release existed (initial start). Preserve the
        # established semantics: remove only the failed first candidate.
        if [ -e "${_atomic_restore_destination}" ] ||
           [ -L "${_atomic_restore_destination}" ]; then
            atomic_remove_tree "${_atomic_restore_destination}" || return 1
        fi
    fi
}
