#!/bin/sh

# Milestone 5 Native Backend v2 Orchestrator.
#
# Orchestrator coordinates public module APIs only. It does not parse,
# normalize, copy, inspect, launch, or manipulate firewall state itself.

orchestrator_stage()
{
    _orchestrator_stage_file="$1"
    _orchestrator_stage_index="$2"
    _orchestrator_stage_total="$3"
    _orchestrator_stage_name="$4"
    _orchestrator_stage_state="$5"
    _orchestrator_stage_message="${6:-}"

    stage_write \
        "${_orchestrator_stage_file}" \
        "${_orchestrator_stage_index}" \
        "${_orchestrator_stage_total}" \
        "${_orchestrator_stage_name}" \
        "${_orchestrator_stage_state}" \
        "${_orchestrator_stage_message}"
}

orchestrator_fail_stage()
{
    stage_fail "$1" "$2" "$3" "$4" "$5"
}

orchestrator_last_error()
{
    _orchestrator_error_file="$1"
    _orchestrator_error_fallback="$2"
    _orchestrator_error_message=""

    if [ -s "${_orchestrator_error_file}" ]; then
        _orchestrator_error_message=$(awk 'NF { line=$0 } END { print line }' \
            "${_orchestrator_error_file}" | \
            sed 's/^ERROR:[[:space:]]*//')
    fi
    [ -n "${_orchestrator_error_message}" ] ||
        _orchestrator_error_message="${_orchestrator_error_fallback}"
    printf '%s\n' "${_orchestrator_error_message}"
}

orchestrator_fail_from_log()
{
    _orchestrator_fail_log_stage_file="$1"
    _orchestrator_fail_log_index="$2"
    _orchestrator_fail_log_total="$3"
    _orchestrator_fail_log_name="$4"
    _orchestrator_fail_log_file="$5"
    _orchestrator_fail_log_fallback="$6"

    [ ! -s "${_orchestrator_fail_log_file}" ] ||
        cat "${_orchestrator_fail_log_file}" >&2
    _orchestrator_fail_log_message=$(orchestrator_last_error \
        "${_orchestrator_fail_log_file}" \
        "${_orchestrator_fail_log_fallback}")
    orchestrator_fail_stage \
        "${_orchestrator_fail_log_stage_file}" \
        "${_orchestrator_fail_log_index}" \
        "${_orchestrator_fail_log_total}" \
        "${_orchestrator_fail_log_name}" \
        "${_orchestrator_fail_log_message}"
}

# Build the real native Voice + ordinary dvtws2 candidate as an artifact
# of the normal Zapret release. Only the existing orchestrator owns this path.
# The candidate is deliberately NOT selected as active traffic.conf while the
# Voice capture belongs exclusively to the shared Apply lifecycle.
orchestrator_stage_native_voice()
{
    _orchestrator_voice_xml="$1"
    _orchestrator_voice_managed="$2"
    _orchestrator_voice_active="$3"
    _orchestrator_voice_logical_wan="$4"
    _orchestrator_voice_rule_base="$5"
    _orchestrator_voice_rule_max="$6"
    _orchestrator_voice_divert="$7"
    _orchestrator_voice_user_traffic="$8"
    _orchestrator_voice_output="$9"
    _orchestrator_voice_layout="${10:-private}"

    _orchestrator_voice_python="${PYTHON_RUNTIME:-${BACKEND_DIR%/backend}/python_runtime.sh}"
    [ -x "${_orchestrator_voice_python}" ] || {
        common_error "native Voice compiler requires qualified Python runtime"
        return 1
    }

    [ -r "${BACKEND_DIR}/voice_release_stage.py" ] || {
        common_error "native Voice release compiler is not installed"
        return 1
    }
    _orchestrator_voice_resolved=$(config_resolve_interface "${_orchestrator_voice_logical_wan}") ||
        return 1

    case "${_orchestrator_voice_layout}" in
        private) set -- ;;
        common) set -- --common-runtime "${_orchestrator_voice_logical_wan}" ;;
        *) common_error "unknown Voice candidate layout"; return 1 ;;
    esac
    "${_orchestrator_voice_python}" "${BACKEND_DIR}/voice_release_stage.py" "$@" \
        "${_orchestrator_voice_xml}" \
        "${_orchestrator_voice_managed}" \
        "${_orchestrator_voice_active}" \
        "${_orchestrator_voice_resolved}" \
        "${_orchestrator_voice_rule_base}" \
        "${_orchestrator_voice_rule_max}" \
        "${_orchestrator_voice_divert}" \
        "${_orchestrator_voice_user_traffic}" \
        "${_orchestrator_voice_output}"
}

# The detached native-Voice build is an inert producer-only operation.
# Ordinary start/reconfigure retain the hard Voice-ON refusal. A future
# original-FD9 owner must supply a distinct, already saved candidate XML;
# this function never activates its output or adopts IPFW/process ownership.
orchestrator_voice_build_preflight()
{
    _orchestrator_voice_build_mode="$1"
    _orchestrator_voice_build_xml="$2"
    _orchestrator_voice_build_out="$3"
    _orchestrator_voice_build_active="$4"
    case "${_orchestrator_voice_build_mode}" in
        ordinary)
            [ "${_orchestrator_voice_build_xml}" = "/conf/config.xml" ] || {
                common_error "ordinary build cannot replace the active Voice XML"
                return 1
            }
            config_voice_staged_only_guard
            ;;
        native-detached|shared-candidate)
            case "${_orchestrator_voice_build_xml}" in
                /*) ;;
                *) common_error "detached Voice XML must use an absolute path"; return 1 ;;
            esac
            case "${_orchestrator_voice_build_out}" in
                /*) ;;
                *) common_error "detached Voice release must use an absolute path"; return 1 ;;
            esac
            [ "${_orchestrator_voice_build_xml}" != "/conf/config.xml" ] &&
            [ -f "${_orchestrator_voice_build_xml}" ] &&
            [ ! -L "${_orchestrator_voice_build_xml}" ] &&
            [ -n "${_orchestrator_voice_build_active}" ] &&
            [ "${_orchestrator_voice_build_out}" != "${_orchestrator_voice_build_active}" ] || {
                common_error "detached Voice candidate must not reuse active inputs"
                return 1
            }
            case "${_orchestrator_voice_build_out}" in
                "${_orchestrator_voice_build_active}"/*)
                    common_error "detached Voice candidate cannot be inside active runtime"
                    return 1
                    ;;
            esac
            ;;
        *)
            common_error "unknown Voice build mode"
            return 1
            ;;
    esac
}

orchestrator_build_release()
{
    _orchestrator_build_config="$1"
    _orchestrator_build_zapret_dir="$2"
    _orchestrator_build_active_dir="$3"
    _orchestrator_build_workspace="$4"
    _orchestrator_build_release="$5"
    _orchestrator_build_stage_file="$6"
    _orchestrator_build_variant="${7:-ordinary}"
    _orchestrator_build_voice_xml="${8:-/conf/config.xml}"
    _orchestrator_build_found_id="${9:-}"
    # Planned found rows are only permitted in the existing shared private
    # workspace. Ordinary Start, Lab and detached callers cannot import them.
    if [ -n "${_orchestrator_build_found_id}" ]; then
        [ "${_orchestrator_build_variant}" = shared-candidate ] &&
        [ "${_orchestrator_build_workspace}" = "/var/db/zapret2/shared-work/${_orchestrator_build_found_id}" ] &&
        [ "${#_orchestrator_build_found_id}" -eq 32 ] || return 1
        case "${_orchestrator_build_found_id}" in *[!a-f0-9]*) return 1 ;; esac
    fi
    _orchestrator_build_total=8
    _orchestrator_build_error="${_orchestrator_build_workspace}/stage-error.log"

    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 1 "${_orchestrator_build_total}" \
        config running "loading generated configuration" || return 1
    : > "${_orchestrator_build_error}"
    config_load "${_orchestrator_build_config}" 2>"${_orchestrator_build_error}" || {
        orchestrator_fail_from_log \
            "${_orchestrator_build_stage_file}" 1 \
            "${_orchestrator_build_total}" config \
            "${_orchestrator_build_error}" \
            "configuration loading failed"
        return 1
    }

    [ "${ZAPRET_ENABLED}" = "1" ] || [ "${_orchestrator_build_variant}" = "shared-candidate" ] || {
        orchestrator_fail_stage \
            "${_orchestrator_build_stage_file}" 1 \
            "${_orchestrator_build_total}" config \
            "service is disabled"
        return 2
    }
    # Only a separate, unpublished native candidate may contain Voice ON.
    # The six-argument legacy callers still take the ordinary fail-closed
    # route before touching their running service or firewall.
    orchestrator_voice_build_preflight \
        "${_orchestrator_build_variant}" "${_orchestrator_build_voice_xml}" \
        "${_orchestrator_build_release}" "${_orchestrator_build_active_dir}" || {
        orchestrator_fail_stage \
            "${_orchestrator_build_stage_file}" 1 \
            "${_orchestrator_build_total}" config \
            "native Voice ON requires the completed transactional runtime"
        return 1
    }
    # P2d: snapshot original generator intermediates ONLY for the common
    # Auto-detect candidate, never for an ordinary Start or Strategy Lab.
    # This emits a *nonactivating* source map after final validation; failure
    # to capture is safe and must not change a working Shared Apply result.
    _orchestrator_origin_capture=
    if [ "${_orchestrator_build_variant}" = "shared-candidate" ] &&
       [ "${HOSTLIST_MODE}" = "auto" ]; then
        _orchestrator_origin_capture="${_orchestrator_build_workspace}/auto-detect-capture"
        mkdir -p "${_orchestrator_origin_capture}/effective" \
            "${_orchestrator_origin_capture}/normalized" \
            "${_orchestrator_origin_capture}/resolved" || _orchestrator_origin_capture=
    fi
    # A genuinely empty Traffic Strategy is allowed; the parser still
    # rejects empty --new segments and invalid nonempty profiles.
    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 1 "${_orchestrator_build_total}" \
        config ok "configuration loaded" || return 1

    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 2 "${_orchestrator_build_total}" \
        parser running "parsing and normalizing Traffic Strategy" || return 1
    _orchestrator_build_registry="${_orchestrator_build_workspace}/target-registry.tsv"
    _orchestrator_build_profile_count=0

    : > "${_orchestrator_build_error}"
    _orchestrator_build_profile_count=$(profile_pipeline_parse \
        "${_orchestrator_build_workspace}" \
        "${_orchestrator_build_profile_count}" \
        "${TRAFFIC_ARGS}" 2>"${_orchestrator_build_error}") || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 2 \
                "${_orchestrator_build_total}" parser \
                "${_orchestrator_build_error}" \
                "strategy parsing failed"
            return 1
        }

    : > "${_orchestrator_build_error}"
    _orchestrator_build_profile_count=$(profile_pipeline_registry \
        "${_orchestrator_build_workspace}" \
        "${_orchestrator_build_profile_count}" \
        "${_orchestrator_build_registry}" 2>"${_orchestrator_build_error}") || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 2 \
                "${_orchestrator_build_total}" parser \
                "${_orchestrator_build_error}" \
                "Target registry generation failed"
            return 1
        }

    : > "${_orchestrator_build_error}"
    _orchestrator_build_profile_count=$(profile_pipeline_target_mode \
        "${_orchestrator_build_workspace}" \
        "${_orchestrator_build_profile_count}" \
        "${HOSTLIST_MODE}" \
        "${_orchestrator_build_registry}" 2>"${_orchestrator_build_error}") || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 2 \
                "${_orchestrator_build_total}" parser \
                "${_orchestrator_build_error}" \
                "Target Mode processing failed"
            return 1
        }

    if [ -n "${_orchestrator_origin_capture}" ] && ! (
        _orchestrator_origin_no=1
        while [ "${_orchestrator_origin_no}" -le "${_orchestrator_build_profile_count}" ]; do
            cp "${_orchestrator_build_workspace}/profile-${_orchestrator_origin_no}.conf" \
                "${_orchestrator_origin_capture}/effective/${_orchestrator_origin_no}" || exit 1
            _orchestrator_origin_no=$((_orchestrator_origin_no + 1))
        done
    ); then
        _orchestrator_origin_capture=
    fi
    : > "${_orchestrator_build_error}"
    _orchestrator_build_profile_count=$(profile_pipeline_normalize \
        "${_orchestrator_build_workspace}" \
        "${_orchestrator_build_profile_count}" \
        2>"${_orchestrator_build_error}") || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 2 \
                "${_orchestrator_build_total}" parser \
                "${_orchestrator_build_error}" \
                "runtime profile normalization failed"
            return 1
        }

    : > "${_orchestrator_build_error}"
    _orchestrator_build_profile_count=$(profile_pipeline_index \
        "${_orchestrator_build_workspace}" \
        "${_orchestrator_build_profile_count}" \
        2>"${_orchestrator_build_error}") || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 2 \
                "${_orchestrator_build_total}" parser \
                "${_orchestrator_build_error}" \
                "placeholder indexing failed"
            return 1
        }

    if [ -n "${_orchestrator_origin_capture}" ] && ! (
        _orchestrator_origin_no=1
        while [ "${_orchestrator_origin_no}" -le "${_orchestrator_build_profile_count}" ]; do
            cp "${_orchestrator_build_workspace}/profile-${_orchestrator_origin_no}.conf" \
                "${_orchestrator_origin_capture}/normalized/${_orchestrator_origin_no}" || exit 1
            _orchestrator_origin_no=$((_orchestrator_origin_no + 1))
        done
    ); then
        _orchestrator_origin_capture=
    fi
    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 2 "${_orchestrator_build_total}" \
        parser ok "strategy parsed and normalized" || return 1

    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 3 "${_orchestrator_build_total}" \
        targets running "preparing and resolving Targets" || return 1
    common_prepare_dir "${_orchestrator_build_release}" || return 1
    _orchestrator_build_managed_source="${_orchestrator_build_release}/managed"
    _orchestrator_build_managed_reference="${_orchestrator_build_active_dir}/managed"

    : > "${_orchestrator_build_error}"
    targets_prepare_managed \
        "${_orchestrator_build_managed_source}" \
        "${YOUTUBE_DOMAINS}" \
        "${TELEGRAM_IPS}" \
        "${USER_DOMAINS}" \
        "${DISCORD_IPS:-}" "${X_IPS:-}" "${SIP_IPS:-}" "${CUSTOM_IPS:-}" \
        "${EXCLUDE_IPSET:-}" "${_orchestrator_build_found_id}" \
        2>"${_orchestrator_build_error}" || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 3 \
                "${_orchestrator_build_total}" targets \
                "${_orchestrator_build_error}" \
                "managed Target validation failed"
            return 1
        }
    : > "${_orchestrator_build_error}"
    _orchestrator_build_exclude_source=$(exclude_prepare \
        "${_orchestrator_build_managed_source}" \
        "${EXCLUDE_DOMAINS}" \
        2>"${_orchestrator_build_error}") || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 3 \
                "${_orchestrator_build_total}" targets \
                "${_orchestrator_build_error}" \
                "Exclude Domains validation failed"
            return 1
        }
    _orchestrator_build_exclude_reference="${_orchestrator_build_managed_reference}/hostlist-exclude.txt"

    _orchestrator_build_catalog="${_orchestrator_build_workspace}/storage-catalog.tsv"
    : > "${_orchestrator_build_error}"
    storage_catalog_build "${_orchestrator_build_catalog}" \
        2>"${_orchestrator_build_error}" || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 3 \
                "${_orchestrator_build_total}" targets \
                "${_orchestrator_build_error}" \
                "Target storage catalog generation failed"
            return 1
        }
    _orchestrator_build_targets="${_orchestrator_build_workspace}/traffic.targets.conf"
    : > "${_orchestrator_build_error}"
    targets_resolve_all_mapped \
        "${_orchestrator_build_workspace}" \
        "${_orchestrator_build_profile_count}" \
        "${_orchestrator_build_registry}" \
        "${_orchestrator_build_catalog}" \
        "${_orchestrator_build_managed_source}" \
        "${_orchestrator_build_managed_reference}" \
        "${_orchestrator_build_zapret_dir}" \
        "${_orchestrator_build_targets}" \
        2>"${_orchestrator_build_error}" || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 3 \
                "${_orchestrator_build_total}" targets \
                "${_orchestrator_build_error}" \
                "Target resolution failed"
            return 1
        }
    if [ -n "${_orchestrator_origin_capture}" ] && ! (
        _orchestrator_origin_no=1
        while [ "${_orchestrator_origin_no}" -le "${_orchestrator_build_profile_count}" ]; do
            cp "${_orchestrator_build_workspace}/profile-${_orchestrator_origin_no}.resolved.conf" \
                "${_orchestrator_origin_capture}/resolved/${_orchestrator_origin_no}" || exit 1
            _orchestrator_origin_no=$((_orchestrator_origin_no + 1))
        done
        : > "${_orchestrator_origin_capture}/bindings" || exit 1
        # The same original registry/storage resolver, not a guessed argv
        # filename. Failure only disables attribution, not common Apply.
        while IFS="$(printf '\t')" read -r _origin_kind _origin_name \
            _origin_option _origin_key _origin_required; do
            [ -n "${_origin_kind}" ] || continue
            _origin_path=$(storage_resolve_roots "${_origin_key}" \
                "${_orchestrator_build_managed_reference}" \
                "${_orchestrator_build_zapret_dir}" \
                "${_orchestrator_build_catalog}") || exit 1
            printf '<%s:%s>\t%s=%s\n' "${_origin_kind}" "${_origin_name}" \
                "${_origin_option}" "${_origin_path}" \
                >> "${_orchestrator_origin_capture}/bindings" || exit 1
        done < "${_orchestrator_build_registry}"
    ); then
        _orchestrator_origin_capture=
    fi
    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 3 "${_orchestrator_build_total}" \
        targets ok "Targets resolved" || return 1

    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 4 "${_orchestrator_build_total}" \
        blobs running "resolving blob declarations" || return 1
    _orchestrator_build_blob_args="${_orchestrator_build_workspace}/blob-args.conf"
    _orchestrator_build_loaded_blobs="${_orchestrator_build_workspace}/loaded-blobs.txt"
    _orchestrator_build_user_traffic="${_orchestrator_build_release}/traffic-user.conf"
    _orchestrator_build_traffic="${_orchestrator_build_release}/traffic.conf"
    : > "${_orchestrator_build_error}"
    blobs_resolve_file \
        "${_orchestrator_build_targets}" \
        "${_orchestrator_build_user_traffic}" \
        "${_orchestrator_build_blob_args}" \
        "${_orchestrator_build_loaded_blobs}" \
        "${_orchestrator_build_zapret_dir}/files/fake" \
        2>"${_orchestrator_build_error}" || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 4 \
                "${_orchestrator_build_total}" blobs \
                "${_orchestrator_build_error}" \
                "blob declaration resolution failed"
            return 1
        }
    # Ordinary and detached builds use only resolved Strategies traffic.
    # The shared candidate generates the merged Voice+Strategies traffic itself.
    if [ "${_orchestrator_build_variant}" != "shared-candidate" ]; then
        cp "${_orchestrator_build_user_traffic}" "${_orchestrator_build_traffic}" || return 1
    fi
    if [ "${_orchestrator_build_variant}" != "ordinary" ]; then
        # Detached build stages an inert private Voice candidate; shared
        # builds compile one merged runtime managed by the common Apply.
        # Building alone never acquires runtime or IPFW ownership.
        _orchestrator_build_voice_native="${_orchestrator_build_release}/voice-native-candidate"
        if [ "${_orchestrator_build_variant}" = "shared-candidate" ]; then
            _orchestrator_build_voice_native="${_orchestrator_build_release}"
            _orchestrator_build_voice_layout=common
        else
            _orchestrator_build_voice_layout=private
        fi
        : > "${_orchestrator_build_error}"
        orchestrator_stage_native_voice \
            "${_orchestrator_build_voice_xml}" \
            "${_orchestrator_build_managed_source}" \
            "${_orchestrator_build_active_dir}" \
            "${WAN_IF}" \
            "${RULE_BASE:-19000}" \
            "${RULE_MAX:-19099}" \
            "${DIVERT_PORT}" \
            "${_orchestrator_build_user_traffic}" \
            "${_orchestrator_build_voice_native}" "${_orchestrator_build_voice_layout}" \
            2>"${_orchestrator_build_error}" || {
                orchestrator_fail_from_log \
                    "${_orchestrator_build_stage_file}" 4 \
                    "${_orchestrator_build_total}" blobs \
                    "${_orchestrator_build_error}" \
                    "native Voice candidate compilation failed"
                return 1
            }
    fi
    _orchestrator_build_extra_input="${_orchestrator_build_workspace}/extra.input.conf"
    _orchestrator_build_extra="${_orchestrator_build_release}/extra.conf"
    common_write_text_file \
        "${_orchestrator_build_extra_input}" "${EXTRA_ARGS}" || return 1
    : > "${_orchestrator_build_error}"
    blobs_resolve_file_append \
        "${_orchestrator_build_extra_input}" \
        "${_orchestrator_build_extra}" \
        "${_orchestrator_build_blob_args}" \
        "${_orchestrator_build_loaded_blobs}" \
        "${_orchestrator_build_zapret_dir}/files/fake" \
        2>"${_orchestrator_build_error}" || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 4 \
                "${_orchestrator_build_total}" blobs \
                "${_orchestrator_build_error}" \
                "Extra Arguments blob resolution failed"
            return 1
        }
    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 4 "${_orchestrator_build_total}" \
        blobs ok "blob declarations resolved" || return 1

    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 5 "${_orchestrator_build_total}" \
        ports running "extracting TCP and UDP ports" || return 1
    _orchestrator_build_tcp="${_orchestrator_build_release}/tcp-ports.txt"
    _orchestrator_build_udp="${_orchestrator_build_release}/udp-ports.txt"
    : > "${_orchestrator_build_error}"
    ports_extract_file \
        "${_orchestrator_build_user_traffic}" \
        "${_orchestrator_build_tcp}" \
        "${_orchestrator_build_udp}" \
        2>"${_orchestrator_build_error}" || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 5 \
                "${_orchestrator_build_total}" ports \
                "${_orchestrator_build_error}" \
                "port extraction failed"
            return 1
        }
    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 5 "${_orchestrator_build_total}" \
        ports ok "ports extracted" || return 1

    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 6 "${_orchestrator_build_total}" \
        generator running "generating dvtws2 arguments" || return 1
    _orchestrator_build_args="${_orchestrator_build_release}/dvtws.args"
    : > "${_orchestrator_build_error}"
    generator_build_args_mapped \
        "${_orchestrator_build_args}" \
        "${DIVERT_PORT}" \
        "${_orchestrator_build_traffic}" \
        "${_orchestrator_build_extra}" \
        "${_orchestrator_build_blob_args}" \
        "${_orchestrator_build_exclude_source}" \
        "${_orchestrator_build_exclude_reference}" \
        "${_orchestrator_build_zapret_dir}/lua/zapret-lib.lua" \
        "${_orchestrator_build_zapret_dir}/lua/zapret-antidpi.lua" \
        "${_orchestrator_build_zapret_dir}/lua/zapret-auto.lua" \
        2>"${_orchestrator_build_error}" || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 6 \
                "${_orchestrator_build_total}" generator \
                "${_orchestrator_build_error}" \
                "argument generation failed"
            return 1
        }
    if [ -n "${_orchestrator_origin_capture}" ] && ! (
        cp "${_orchestrator_build_args}" "${_orchestrator_origin_capture}/assembled" || exit 1
        {
            printf '%s\n' "--port=${DIVERT_PORT}"
            printf '%s\n' "--lua-init=@${_orchestrator_build_zapret_dir}/lua/zapret-lib.lua" \
                "--lua-init=@${_orchestrator_build_zapret_dir}/lua/zapret-antidpi.lua" \
                "--lua-init=@${_orchestrator_build_zapret_dir}/lua/zapret-auto.lua"
            cat "${_orchestrator_build_blob_args}"
        } > "${_orchestrator_origin_capture}/preamble" || exit 1
        # This optional global domain tail is added by the ORIGINAL
        # generator only for a nonempty Exclude Domains file. A fabricated
        # tail would make every normal empty-exclusion P2d map fail closed.
        {
            if [ -s "${_orchestrator_build_exclude_source}" ]; then
                printf '%s\n' "--hostlist-exclude=${_orchestrator_build_exclude_reference}"
            fi
            printf '%s\n' "--ipset-exclude=${_orchestrator_build_managed_reference}/ipset-exclude.txt"
        } > "${_orchestrator_origin_capture}/overlays" || exit 1
    ); then
        _orchestrator_origin_capture=
    fi
    # Mandatory global IP exclusions are profile-scoped native options.
    # Apply after Extra and Voice composition, before any dry-run or sealing.
    : > "${_orchestrator_build_error}"
    generator_apply_final_exclusions apply \
        "${_orchestrator_build_args}" \
        "${_orchestrator_build_exclude_source}" \
        "${_orchestrator_build_exclude_reference}" \
        "${_orchestrator_build_managed_source}/ipset-exclude.txt" \
        "${_orchestrator_build_managed_reference}/ipset-exclude.txt" \
        "${_orchestrator_build_active_dir}" \
        "${_orchestrator_build_release}" \
        "${_orchestrator_build_zapret_dir}" \
        2>"${_orchestrator_build_error}" || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 6 \
                "${_orchestrator_build_total}" generator \
                "${_orchestrator_build_error}" \
                "mandatory per-profile IPSet exclusion failed"
            return 1
        }
    # The original final writer may atomically replace argv after its global
    # exclusion pass. Pin the exact original sealed-ref permission contract,
    # without reassembling the native argv or introducing another generator.
    chmod 0600 "${_orchestrator_build_args}" || {
        common_error "original engine arguments permission qualification failed"
        return 1
    }
    # Only explicit native-detached evidence needs a private argv/IPFW
    # handoff; shared-candidate uses its one ordinary release generator.
    if [ "${_orchestrator_build_variant}" = "native-detached" ]; then
        _orchestrator_build_native_args="${_orchestrator_build_voice_native}/dvtws.args"
        : > "${_orchestrator_build_error}"
        generator_build_args_mapped \
            "${_orchestrator_build_native_args}" \
            "${DIVERT_PORT}" \
            "${_orchestrator_build_voice_native}/traffic.conf" \
            "${_orchestrator_build_extra}" \
            "${_orchestrator_build_blob_args}" \
            "${_orchestrator_build_exclude_source}" \
            "${_orchestrator_build_exclude_reference}" \
            "${_orchestrator_build_zapret_dir}/lua/zapret-lib.lua" \
            "${_orchestrator_build_zapret_dir}/lua/zapret-antidpi.lua" \
            "${_orchestrator_build_zapret_dir}/lua/zapret-auto.lua" \
            2>"${_orchestrator_build_error}" || {
                orchestrator_fail_from_log \
                    "${_orchestrator_build_stage_file}" 6 \
                    "${_orchestrator_build_total}" generator \
                    "${_orchestrator_build_error}" \
                    "native Voice engine argument generation failed"
                return 1
            }
        # Mandatory global IP exclusions are profile-scoped native options.
        # Apply after Extra and Voice composition, before any dry-run or sealing.
        : > "${_orchestrator_build_error}"
        generator_apply_final_exclusions apply \
            "${_orchestrator_build_native_args}" \
            "${_orchestrator_build_exclude_source}" \
            "${_orchestrator_build_exclude_reference}" \
            "${_orchestrator_build_managed_source}/ipset-exclude.txt" \
            "${_orchestrator_build_managed_reference}/ipset-exclude.txt" \
            "${_orchestrator_build_active_dir}" \
            "${_orchestrator_build_release}" \
            "${_orchestrator_build_zapret_dir}" \
            2>"${_orchestrator_build_error}" || {
                orchestrator_fail_from_log \
                    "${_orchestrator_build_stage_file}" 6 \
                    "${_orchestrator_build_total}" generator \
                    "${_orchestrator_build_error}" \
                    "mandatory per-profile IPSet exclusion failed"
                return 1
            }
        chmod 0600 "${_orchestrator_build_native_args}" || {
            common_error "original native Voice arguments permission qualification failed"
            return 1
        }
        # Bind the generated one-engine argv to destination-scoped IPFW rules.
        # This writes ONLY release-local private manifest/proof files. IPFW,
        # current dvtws2 and ordinary Strategies remain unchanged.
        : > "${_orchestrator_build_error}"
        "${_orchestrator_voice_python}" \
            "${BACKEND_DIR}/voice_handoff_preflight.py" \
            "${_orchestrator_build_voice_native}" \
            "${_orchestrator_build_native_args}" \
            "${_orchestrator_build_user_traffic}" \
            "${_orchestrator_build_tcp}" \
            "${_orchestrator_build_udp}" \
            "${_orchestrator_build_voice_xml}" \
            2>"${_orchestrator_build_error}" || {
                orchestrator_fail_from_log \
                    "${_orchestrator_build_stage_file}" 6 \
                    "${_orchestrator_build_total}" generator \
                    "${_orchestrator_build_error}" \
                    "native Voice engine/IPFW handoff compilation failed"
                return 1
            }
    fi
    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 6 "${_orchestrator_build_total}" \
        generator ok "arguments generated" || return 1

    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 7 "${_orchestrator_build_total}" \
        validator running "validating staged release" || return 1
    : > "${_orchestrator_build_error}"
    validator_validate_build_mapped \
        "${_orchestrator_build_args}" \
        "${_orchestrator_build_user_traffic}" \
        "${_orchestrator_build_tcp}" \
        "${_orchestrator_build_udp}" \
        "${_orchestrator_build_zapret_dir}" \
        "${_orchestrator_build_active_dir}" \
        "${_orchestrator_build_release}" \
        2>"${_orchestrator_build_error}" || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 7 \
                "${_orchestrator_build_total}" validator \
                "${_orchestrator_build_error}" \
                "staged release validation failed"
            return 1
        }
    # Mandatory global IP exclusions are profile-scoped native options.
    # Apply after Extra and Voice composition, before any dry-run or sealing.
    : > "${_orchestrator_build_error}"
    generator_apply_final_exclusions audit \
        "${_orchestrator_build_args}" \
        "${_orchestrator_build_exclude_source}" \
        "${_orchestrator_build_exclude_reference}" \
        "${_orchestrator_build_managed_source}/ipset-exclude.txt" \
        "${_orchestrator_build_managed_reference}/ipset-exclude.txt" \
        "${_orchestrator_build_active_dir}" \
        "${_orchestrator_build_release}" \
        "${_orchestrator_build_zapret_dir}" \
        2>"${_orchestrator_build_error}" || {
            orchestrator_fail_from_log \
                "${_orchestrator_build_stage_file}" 6 \
                "${_orchestrator_build_total}" generator \
                "${_orchestrator_build_error}" \
                "staged per-profile IPSet attestation failed"
            return 1
        }
    # Offline candidate production is also useful before engine installation.
    # Apply/start must require the installed engine separately; when present,
    # its native parser checks the exact combined candidate before activation.
    _orchestrator_build_engine="${_orchestrator_build_zapret_dir}/binaries/my/dvtws2"
    if [ "${_orchestrator_build_variant}" = "shared-candidate" ] &&
       [ -x "${_orchestrator_build_engine}" ]; then
        validator_validate_engine_mapped \
            "${_orchestrator_build_engine}" "${_orchestrator_build_args}" \
            "${_orchestrator_build_active_dir}" "${_orchestrator_build_release}" \
            "${_orchestrator_voice_python}" 2>"${_orchestrator_build_error}" || {
                orchestrator_fail_from_log \
                    "${_orchestrator_build_stage_file}" 7 \
                    "${_orchestrator_build_total}" validator \
                    "${_orchestrator_build_error}" "installed engine rejected candidate"
                return 1
            }
    fi
    # P2d: the output is a nonactivating P0 source map in the same release
    # that Shared Apply will seal under original FD9. This does NOT append
    # --hostlist-auto or create the P2c authorized schema=2 map. Any missing
    # or uncertain stage refuses attribution without blocking ordinary Apply.
    if [ -n "${_orchestrator_origin_capture}" ]; then
        _orchestrator_origin_python="${PYTHON_RUNTIME:-${BACKEND_DIR%/backend}/python_runtime.sh}"
        if [ -x "${_orchestrator_origin_python}" ] &&
           [ -r "${BACKEND_DIR}/auto_detect_origin_map.py" ]; then
            "${_orchestrator_origin_python}" "${BACKEND_DIR}/auto_detect_origin_map.py" \
                emit "${_orchestrator_build_workspace}" "${HOSTLIST_MODE}" \
                2>"${_orchestrator_origin_capture}/refusal.log" || :
        fi
    fi
    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 7 "${_orchestrator_build_total}" \
        validator ok "staged release validated" || return 1
    orchestrator_stage \
        "${_orchestrator_build_stage_file}" 8 "${_orchestrator_build_total}" \
        ready ok "release build is ready" || return 1
}

orchestrator_stop_processes()
{
    # One ordinary supervisor -> child Stop boundary. Callers retain FD9,
    # their ownership admission, post-stop census, IPFW and rollback.
    # Bound Auto Stop must retain its separate between-signal attestation.
    [ "$#" -eq 4 ] || [ "$#" -eq 5 ] || return 64
    if [ "$#" -eq 5 ]; then
        orchestrator_stage "$5" 1 3 supervisor running \
            "stopping runtime supervisor" || return 1
    fi
    supervisor_stop "$1" "$2" || return 1
    if [ "$#" -eq 5 ]; then
        orchestrator_stage "$5" 2 3 launcher running \
            "stopping dvtws2" || return 1
    fi
    launcher_stop "$3" "$4" || return 1
}

orchestrator_cleanup_runtime()
{
    _orchestrator_cleanup_child="$1"
    _orchestrator_cleanup_supervisor_daemon="$2"
    _orchestrator_cleanup_supervisor_monitor="$3"
    _orchestrator_cleanup_rule_base="$4"
    _orchestrator_cleanup_rule_max="$5"

    orchestrator_stop_processes \
        "${_orchestrator_cleanup_supervisor_daemon}" \
        "${_orchestrator_cleanup_supervisor_monitor}" \
        "${_orchestrator_cleanup_child}" 5 || return 1
    firewall_remove_rules \
        "${_orchestrator_cleanup_rule_base}" \
        "${_orchestrator_cleanup_rule_max}"
}

orchestrator_runtime_is_complete()
{
    _orchestrator_complete_child="$1"
    _orchestrator_complete_monitor="$2"
    _orchestrator_complete_rule_base="$3"
    _orchestrator_complete_rule_max="$4"
    _orchestrator_complete_active_dir="$5"

    launcher_is_running "${_orchestrator_complete_child}" &&
    supervisor_is_running "${_orchestrator_complete_monitor}" &&
    firewall_rules_present \
        "${_orchestrator_complete_rule_base}" \
        "${_orchestrator_complete_rule_max}"
}

orchestrator_native_start()
{
    _orchestrator_start_config="$1"
    _orchestrator_start_zapret_dir="$2"
    _orchestrator_start_active_dir="$3"
    _orchestrator_start_backup_root="$4"
    _orchestrator_start_dvtws_bin="$5"
    _orchestrator_start_child_pid="$6"
    _orchestrator_start_supervisor_daemon="$7"
    _orchestrator_start_supervisor_monitor="$8"
    _orchestrator_start_supervisor_loop="$9"
    shift 9
    _orchestrator_start_service_script="$1"
    _orchestrator_start_rule_base="$2"
    _orchestrator_start_rule_max="$3"
    _orchestrator_start_stage_file="$4"
    _orchestrator_start_log="$5"
    _orchestrator_start_supervisor_log="$6"
    _orchestrator_start_total=13

    # Saved Voice ON requires the existing shared runtime owner.
    # Check BEFORE runtime_is_complete returns success and, crucially,
    # BEFORE cleanup_runtime stops any currently working process/rules.
    # Reconfigure already builds before stopping; start used to clean first.
    if [ -r "${_orchestrator_start_config}" ]; then
        config_load "${_orchestrator_start_config}" || return 1
        # Global OFF must still be permitted to stop Zapret; a native Voice
        # ON preference is not an independent request to start the daemon.
        if [ "${ZAPRET_ENABLED:-0}" = 1 ]; then
            config_voice_staged_only_guard || {
                common_error "native Voice preflight refused; current runtime left untouched"
                return 1
            }
        fi
    fi

    if orchestrator_runtime_is_complete \
        "${_orchestrator_start_child_pid}" \
        "${_orchestrator_start_supervisor_monitor}" \
        "${_orchestrator_start_rule_base}" \
        "${_orchestrator_start_rule_max}" \
        "${_orchestrator_start_active_dir}"; then
        launcher_status "${_orchestrator_start_child_pid}"
        return 0
    fi

    orchestrator_cleanup_runtime \
        "${_orchestrator_start_child_pid}" \
        "${_orchestrator_start_supervisor_daemon}" \
        "${_orchestrator_start_supervisor_monitor}" \
        "${_orchestrator_start_rule_base}" \
        "${_orchestrator_start_rule_max}" || return 1

    _orchestrator_start_workspace=$(common_create_workspace \
        zapret-orchestrator) || return 1
    _orchestrator_start_release="${_orchestrator_start_workspace}/release"

    orchestrator_build_release \
        "${_orchestrator_start_config}" \
        "${_orchestrator_start_zapret_dir}" \
        "${_orchestrator_start_active_dir}" \
        "${_orchestrator_start_workspace}" \
        "${_orchestrator_start_release}" \
        "${_orchestrator_start_stage_file}"
    _orchestrator_start_build_status=$?

    if [ "${_orchestrator_start_build_status}" -eq 2 ]; then
        common_cleanup_dir "${_orchestrator_start_workspace}"
        echo "zapret is not running (disabled in settings)"
        return 0
    fi
    [ "${_orchestrator_start_build_status}" -eq 0 ] || {
        common_cleanup_dir "${_orchestrator_start_workspace}"
        return 1
    }

    common_set_directory_mode "${_orchestrator_start_release}" 0755 || {
        common_cleanup_dir "${_orchestrator_start_workspace}"
        return 1
    }
    validator_validate_runtime_modes "${_orchestrator_start_release}" || {
        common_cleanup_dir "${_orchestrator_start_workspace}"
        return 1
    }

    orchestrator_stage \
        "${_orchestrator_start_stage_file}" 9 "${_orchestrator_start_total}" \
        atomic running "activating validated release" || return 1

    _orchestrator_start_backup=$(atomic_install_tree \
        "${_orchestrator_start_release}" \
        "${_orchestrator_start_active_dir}" \
        "${_orchestrator_start_backup_root}") || {
            common_cleanup_dir "${_orchestrator_start_workspace}"
            orchestrator_fail_stage \
                "${_orchestrator_start_stage_file}" 9 \
                "${_orchestrator_start_total}" atomic \
                "atomic activation failed"
            return 1
        }
    common_cleanup_dir "${_orchestrator_start_workspace}"

    orchestrator_stage \
        "${_orchestrator_start_stage_file}" 10 "${_orchestrator_start_total}" \
        launcher running "starting one dvtws2 instance" || return 1

    if ! launcher_start_once \
        "${_orchestrator_start_dvtws_bin}" \
        "${_orchestrator_start_active_dir}/dvtws.args" \
        "${_orchestrator_start_child_pid}" \
        "${_orchestrator_start_log}" 5; then
        launcher_stop "${_orchestrator_start_child_pid}" 2 || return 1
        atomic_restore_tree \
            "${_orchestrator_start_active_dir}" \
            "${_orchestrator_start_backup}" || true
        orchestrator_fail_stage \
            "${_orchestrator_start_stage_file}" 10 \
            "${_orchestrator_start_total}" launcher \
            "dvtws2 failed the startup stability check"
        return 1
    fi

    orchestrator_stage \
        "${_orchestrator_start_stage_file}" 10 "${_orchestrator_start_total}" \
        launcher ok "dvtws2 passed the stability window" || return 1
    orchestrator_stage \
        "${_orchestrator_start_stage_file}" 11 "${_orchestrator_start_total}" \
        firewall running "installing divert rules" || return 1

    if ! firewall_prepare; then
        orchestrator_cleanup_runtime \
            "${_orchestrator_start_child_pid}" \
            "${_orchestrator_start_supervisor_daemon}" \
            "${_orchestrator_start_supervisor_monitor}" \
            "${_orchestrator_start_rule_base}" \
            "${_orchestrator_start_rule_max}" || return 1
        atomic_restore_tree \
            "${_orchestrator_start_active_dir}" \
            "${_orchestrator_start_backup}" || true
        orchestrator_fail_stage \
            "${_orchestrator_start_stage_file}" 11 \
            "${_orchestrator_start_total}" firewall \
            "firewall preparation failed"
        return 1
    fi

    _orchestrator_start_wan=$(config_resolve_interface "${WAN_IF}") || {
        orchestrator_cleanup_runtime \
            "${_orchestrator_start_child_pid}" \
            "${_orchestrator_start_supervisor_daemon}" \
            "${_orchestrator_start_supervisor_monitor}" \
            "${_orchestrator_start_rule_base}" \
            "${_orchestrator_start_rule_max}" || return 1
        atomic_restore_tree \
            "${_orchestrator_start_active_dir}" \
            "${_orchestrator_start_backup}" || true
        orchestrator_fail_stage \
            "${_orchestrator_start_stage_file}" 11 \
            "${_orchestrator_start_total}" firewall \
            "WAN interface resolution failed for '${WAN_IF}'"
        return 1
    }

    if ! firewall_install_runtime_rules \
        "${_orchestrator_start_active_dir}/tcp-ports.txt" \
        "${_orchestrator_start_active_dir}/udp-ports.txt" \
        "${_orchestrator_start_wan}" \
        "${DIVERT_PORT}" \
        "${_orchestrator_start_rule_base}" \
        "${_orchestrator_start_rule_max}"; then
        orchestrator_cleanup_runtime \
            "${_orchestrator_start_child_pid}" \
            "${_orchestrator_start_supervisor_daemon}" \
            "${_orchestrator_start_supervisor_monitor}" \
            "${_orchestrator_start_rule_base}" \
            "${_orchestrator_start_rule_max}" || return 1
        atomic_restore_tree \
            "${_orchestrator_start_active_dir}" \
            "${_orchestrator_start_backup}" || true
        orchestrator_fail_stage \
            "${_orchestrator_start_stage_file}" 11 \
            "${_orchestrator_start_total}" firewall \
            "divert rule installation failed"
        return 1
    fi

    orchestrator_stage \
        "${_orchestrator_start_stage_file}" 11 "${_orchestrator_start_total}" \
        firewall ok "WAN ${WAN_IF} resolved to ${_orchestrator_start_wan}" ||
        return 1
    orchestrator_stage \
        "${_orchestrator_start_stage_file}" 12 "${_orchestrator_start_total}" \
        supervisor running "starting runtime supervisor" || return 1

    if ! supervisor_start \
        "${_orchestrator_start_supervisor_loop}" \
        "${_orchestrator_start_supervisor_daemon}" \
        "${_orchestrator_start_supervisor_monitor}" \
        "${_orchestrator_start_child_pid}" \
        "${_orchestrator_start_service_script}" \
        "${_orchestrator_start_dvtws_bin}" \
        "${_orchestrator_start_supervisor_log}"; then
        orchestrator_cleanup_runtime \
            "${_orchestrator_start_child_pid}" \
            "${_orchestrator_start_supervisor_daemon}" \
            "${_orchestrator_start_supervisor_monitor}" \
            "${_orchestrator_start_rule_base}" \
            "${_orchestrator_start_rule_max}" || return 1
        atomic_restore_tree \
            "${_orchestrator_start_active_dir}" \
            "${_orchestrator_start_backup}" || true
        orchestrator_fail_stage \
            "${_orchestrator_start_stage_file}" 12 \
            "${_orchestrator_start_total}" supervisor \
            "runtime supervisor failed to start"
        return 1
    fi

    orchestrator_stage \
        "${_orchestrator_start_stage_file}" 12 "${_orchestrator_start_total}" \
        supervisor ok "runtime supervisor active" || return 1
    orchestrator_stage \
        "${_orchestrator_start_stage_file}" 13 "${_orchestrator_start_total}" \
        ready ok "zapret is ready" || return 1

    launcher_status "${_orchestrator_start_child_pid}"
}

orchestrator_restore_previous_runtime()
{
    _orchestrator_restore_active_dir="$1"
    _orchestrator_restore_backup="$2"
    _orchestrator_restore_old_complete="$3"
    _orchestrator_restore_dvtws_bin="$4"
    _orchestrator_restore_child_pid="$5"
    _orchestrator_restore_supervisor_daemon="$6"
    _orchestrator_restore_supervisor_monitor="$7"
    _orchestrator_restore_supervisor_loop="$8"
    _orchestrator_restore_service_script="$9"
    shift 9
    _orchestrator_restore_firewall_snapshot="$1"
    _orchestrator_restore_rule_base="$2"
    _orchestrator_restore_rule_max="$3"
    _orchestrator_restore_log="$4"
    _orchestrator_restore_supervisor_log="$5"

    orchestrator_stop_processes \
        "${_orchestrator_restore_supervisor_daemon}" \
        "${_orchestrator_restore_supervisor_monitor}" \
        "${_orchestrator_restore_child_pid}" 2 || return 1

    atomic_restore_tree \
        "${_orchestrator_restore_active_dir}" \
        "${_orchestrator_restore_backup}" || return 1

    if [ "${_orchestrator_restore_old_complete}" = "1" ]; then
        launcher_start_once \
            "${_orchestrator_restore_dvtws_bin}" \
            "${_orchestrator_restore_active_dir}/dvtws.args" \
            "${_orchestrator_restore_child_pid}" \
            "${_orchestrator_restore_log}" 5 || return 1
        firewall_restore_rules \
            "${_orchestrator_restore_firewall_snapshot}" \
            "${_orchestrator_restore_rule_base}" \
            "${_orchestrator_restore_rule_max}" || return 1
        supervisor_start \
            "${_orchestrator_restore_supervisor_loop}" \
            "${_orchestrator_restore_supervisor_daemon}" \
            "${_orchestrator_restore_supervisor_monitor}" \
            "${_orchestrator_restore_child_pid}" \
            "${_orchestrator_restore_service_script}" \
            "${_orchestrator_restore_dvtws_bin}" \
            "${_orchestrator_restore_supervisor_log}" || return 1
    else
        firewall_remove_rules \
            "${_orchestrator_restore_rule_base}" \
            "${_orchestrator_restore_rule_max}"
    fi
}

orchestrator_reconfigure_failure()
{
    _orchestrator_failure_stage_file="$1"
    _orchestrator_failure_index="$2"
    _orchestrator_failure_total="$3"
    _orchestrator_failure_name="$4"
    _orchestrator_failure_message="$5"
    shift 5

    if orchestrator_restore_previous_runtime "$@"; then
        orchestrator_fail_stage \
            "${_orchestrator_failure_stage_file}" \
            "${_orchestrator_failure_index}" \
            "${_orchestrator_failure_total}" \
            "${_orchestrator_failure_name}" \
            "${_orchestrator_failure_message}; previous runtime restored"
    else
        orchestrator_fail_stage \
            "${_orchestrator_failure_stage_file}" \
            "${_orchestrator_failure_index}" \
            "${_orchestrator_failure_total}" \
            rollback \
            "${_orchestrator_failure_message}; rollback failed"
        common_error "${_orchestrator_failure_message}; rollback failed"
    fi
    return 1
}

orchestrator_native_reconfigure()
{
    _orchestrator_reconfigure_config="$1"
    _orchestrator_reconfigure_zapret_dir="$2"
    _orchestrator_reconfigure_active_dir="$3"
    _orchestrator_reconfigure_backup_root="$4"
    _orchestrator_reconfigure_dvtws_bin="$5"
    _orchestrator_reconfigure_child_pid="$6"
    _orchestrator_reconfigure_supervisor_daemon="$7"
    _orchestrator_reconfigure_supervisor_monitor="$8"
    _orchestrator_reconfigure_supervisor_loop="$9"
    shift 9
    _orchestrator_reconfigure_service_script="$1"
    _orchestrator_reconfigure_rule_base="$2"
    _orchestrator_reconfigure_rule_max="$3"
    _orchestrator_reconfigure_stage_file="$4"
    _orchestrator_reconfigure_log="$5"
    _orchestrator_reconfigure_supervisor_log="$6"
    _orchestrator_reconfigure_total=13

    _orchestrator_reconfigure_workspace=$(common_create_workspace \
        zapret-reconfigure) || return 1
    _orchestrator_reconfigure_release="${_orchestrator_reconfigure_workspace}/release"
    _orchestrator_reconfigure_firewall_snapshot="${_orchestrator_reconfigure_workspace}/ipfw.rules"

    # Build and validate the complete candidate while the old process,
    # supervisor, firewall rules, and active tree remain untouched.
    orchestrator_build_release \
        "${_orchestrator_reconfigure_config}" \
        "${_orchestrator_reconfigure_zapret_dir}" \
        "${_orchestrator_reconfigure_active_dir}" \
        "${_orchestrator_reconfigure_workspace}" \
        "${_orchestrator_reconfigure_release}" \
        "${_orchestrator_reconfigure_stage_file}"
    _orchestrator_reconfigure_build_status=$?

    if [ "${_orchestrator_reconfigure_build_status}" -eq 2 ]; then
        common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
        orchestrator_native_stop \
            "${_orchestrator_reconfigure_child_pid}" \
            "${_orchestrator_reconfigure_supervisor_daemon}" \
            "${_orchestrator_reconfigure_supervisor_monitor}" \
            "${_orchestrator_reconfigure_rule_base}" \
            "${_orchestrator_reconfigure_rule_max}" \
            "${_orchestrator_reconfigure_stage_file}"
        return $?
    fi
    [ "${_orchestrator_reconfigure_build_status}" -eq 0 ] || {
        common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
        return 1
    }

    common_set_directory_mode \
        "${_orchestrator_reconfigure_release}" 0755 || {
            common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
            orchestrator_fail_stage \
                "${_orchestrator_reconfigure_stage_file}" 7 \
                "${_orchestrator_reconfigure_total}" validator \
                "cannot set candidate runtime directory mode"
            return 1
        }
    validator_validate_runtime_modes \
        "${_orchestrator_reconfigure_release}" || {
            common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
            orchestrator_fail_stage \
                "${_orchestrator_reconfigure_stage_file}" 7 \
                "${_orchestrator_reconfigure_total}" validator \
                "candidate runtime permissions are invalid"
            return 1
        }

    # Perform every preflight that can be completed without touching the
    # currently active runtime.
    firewall_prepare || {
        common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
        orchestrator_fail_stage \
            "${_orchestrator_reconfigure_stage_file}" 11 \
            "${_orchestrator_reconfigure_total}" firewall \
            "firewall preflight failed"
        return 1
    }
    _orchestrator_reconfigure_wan=$(config_resolve_interface "${WAN_IF}") || {
        common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
        orchestrator_fail_stage \
            "${_orchestrator_reconfigure_stage_file}" 11 \
            "${_orchestrator_reconfigure_total}" firewall \
            "WAN interface resolution failed for '${WAN_IF}'"
        return 1
    }
    firewall_snapshot_rules \
        "${_orchestrator_reconfigure_rule_base}" \
        "${_orchestrator_reconfigure_rule_max}" \
        "${_orchestrator_reconfigure_firewall_snapshot}" || {
            common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
            orchestrator_fail_stage \
                "${_orchestrator_reconfigure_stage_file}" 11 \
                "${_orchestrator_reconfigure_total}" firewall \
                "cannot snapshot current firewall rules"
            return 1
        }

    _orchestrator_reconfigure_old_complete=0
    if orchestrator_runtime_is_complete \
        "${_orchestrator_reconfigure_child_pid}" \
        "${_orchestrator_reconfigure_supervisor_monitor}" \
        "${_orchestrator_reconfigure_rule_base}" \
        "${_orchestrator_reconfigure_rule_max}" \
        "${_orchestrator_reconfigure_active_dir}"; then
        _orchestrator_reconfigure_old_complete=1
    fi

    orchestrator_stage \
        "${_orchestrator_reconfigure_stage_file}" 9 \
        "${_orchestrator_reconfigure_total}" atomic running \
        "activating validated candidate" || {
            common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
            return 1
        }
    _orchestrator_reconfigure_backup=$(atomic_install_tree \
        "${_orchestrator_reconfigure_release}" \
        "${_orchestrator_reconfigure_active_dir}" \
        "${_orchestrator_reconfigure_backup_root}") || {
            common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
            orchestrator_fail_stage \
                "${_orchestrator_reconfigure_stage_file}" 9 \
                "${_orchestrator_reconfigure_total}" atomic \
                "atomic activation failed; previous runtime kept"
            return 1
        }
    orchestrator_stage \
        "${_orchestrator_reconfigure_stage_file}" 9 \
        "${_orchestrator_reconfigure_total}" atomic ok \
        "validated candidate activated" || true

    # Stop only the supervisor and process. Existing divert rules remain in
    # place until the replacement process has passed its stability window.
    orchestrator_stop_processes \
        "${_orchestrator_reconfigure_supervisor_daemon}" \
        "${_orchestrator_reconfigure_supervisor_monitor}" \
        "${_orchestrator_reconfigure_child_pid}" 5 || return 1

    orchestrator_stage \
        "${_orchestrator_reconfigure_stage_file}" 10 \
        "${_orchestrator_reconfigure_total}" launcher running \
        "starting replacement dvtws2 instance" || true
    if ! launcher_start_once \
        "${_orchestrator_reconfigure_dvtws_bin}" \
        "${_orchestrator_reconfigure_active_dir}/dvtws.args" \
        "${_orchestrator_reconfigure_child_pid}" \
        "${_orchestrator_reconfigure_log}" 5; then
        orchestrator_reconfigure_failure \
            "${_orchestrator_reconfigure_stage_file}" 10 \
            "${_orchestrator_reconfigure_total}" launcher \
            "replacement dvtws2 failed the startup stability check" \
            "${_orchestrator_reconfigure_active_dir}" \
            "${_orchestrator_reconfigure_backup}" \
            "${_orchestrator_reconfigure_old_complete}" \
            "${_orchestrator_reconfigure_dvtws_bin}" \
            "${_orchestrator_reconfigure_child_pid}" \
            "${_orchestrator_reconfigure_supervisor_daemon}" \
            "${_orchestrator_reconfigure_supervisor_monitor}" \
            "${_orchestrator_reconfigure_supervisor_loop}" \
            "${_orchestrator_reconfigure_service_script}" \
            "${_orchestrator_reconfigure_firewall_snapshot}" \
            "${_orchestrator_reconfigure_rule_base}" \
            "${_orchestrator_reconfigure_rule_max}" \
            "${_orchestrator_reconfigure_log}" \
            "${_orchestrator_reconfigure_supervisor_log}"
        _orchestrator_reconfigure_status=$?
        common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
        return "${_orchestrator_reconfigure_status}"
    fi
    orchestrator_stage \
        "${_orchestrator_reconfigure_stage_file}" 10 \
        "${_orchestrator_reconfigure_total}" launcher ok \
        "replacement dvtws2 passed the stability window" || true

    orchestrator_stage \
        "${_orchestrator_reconfigure_stage_file}" 11 \
        "${_orchestrator_reconfigure_total}" firewall running \
        "replacing divert rules" || true
    if ! firewall_install_runtime_rules \
        "${_orchestrator_reconfigure_active_dir}/tcp-ports.txt" \
        "${_orchestrator_reconfigure_active_dir}/udp-ports.txt" \
        "${_orchestrator_reconfigure_wan}" \
        "${DIVERT_PORT}" \
        "${_orchestrator_reconfigure_rule_base}" \
        "${_orchestrator_reconfigure_rule_max}"; then
        orchestrator_reconfigure_failure \
            "${_orchestrator_reconfigure_stage_file}" 11 \
            "${_orchestrator_reconfigure_total}" firewall \
            "replacement divert rule installation failed" \
            "${_orchestrator_reconfigure_active_dir}" \
            "${_orchestrator_reconfigure_backup}" \
            "${_orchestrator_reconfigure_old_complete}" \
            "${_orchestrator_reconfigure_dvtws_bin}" \
            "${_orchestrator_reconfigure_child_pid}" \
            "${_orchestrator_reconfigure_supervisor_daemon}" \
            "${_orchestrator_reconfigure_supervisor_monitor}" \
            "${_orchestrator_reconfigure_supervisor_loop}" \
            "${_orchestrator_reconfigure_service_script}" \
            "${_orchestrator_reconfigure_firewall_snapshot}" \
            "${_orchestrator_reconfigure_rule_base}" \
            "${_orchestrator_reconfigure_rule_max}" \
            "${_orchestrator_reconfigure_log}" \
            "${_orchestrator_reconfigure_supervisor_log}"
        _orchestrator_reconfigure_status=$?
        common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
        return "${_orchestrator_reconfigure_status}"
    fi
    orchestrator_stage \
        "${_orchestrator_reconfigure_stage_file}" 11 \
        "${_orchestrator_reconfigure_total}" firewall ok \
        "divert rules replaced" || true

    orchestrator_stage \
        "${_orchestrator_reconfigure_stage_file}" 12 \
        "${_orchestrator_reconfigure_total}" supervisor running \
        "starting replacement runtime supervisor" || true
    if ! supervisor_start \
        "${_orchestrator_reconfigure_supervisor_loop}" \
        "${_orchestrator_reconfigure_supervisor_daemon}" \
        "${_orchestrator_reconfigure_supervisor_monitor}" \
        "${_orchestrator_reconfigure_child_pid}" \
        "${_orchestrator_reconfigure_service_script}" \
        "${_orchestrator_reconfigure_dvtws_bin}" \
        "${_orchestrator_reconfigure_supervisor_log}"; then
        orchestrator_reconfigure_failure \
            "${_orchestrator_reconfigure_stage_file}" 12 \
            "${_orchestrator_reconfigure_total}" supervisor \
            "replacement runtime supervisor failed to start" \
            "${_orchestrator_reconfigure_active_dir}" \
            "${_orchestrator_reconfigure_backup}" \
            "${_orchestrator_reconfigure_old_complete}" \
            "${_orchestrator_reconfigure_dvtws_bin}" \
            "${_orchestrator_reconfigure_child_pid}" \
            "${_orchestrator_reconfigure_supervisor_daemon}" \
            "${_orchestrator_reconfigure_supervisor_monitor}" \
            "${_orchestrator_reconfigure_supervisor_loop}" \
            "${_orchestrator_reconfigure_service_script}" \
            "${_orchestrator_reconfigure_firewall_snapshot}" \
            "${_orchestrator_reconfigure_rule_base}" \
            "${_orchestrator_reconfigure_rule_max}" \
            "${_orchestrator_reconfigure_log}" \
            "${_orchestrator_reconfigure_supervisor_log}"
        _orchestrator_reconfigure_status=$?
        common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
        return "${_orchestrator_reconfigure_status}"
    fi

    orchestrator_stage \
        "${_orchestrator_reconfigure_stage_file}" 12 \
        "${_orchestrator_reconfigure_total}" supervisor ok \
        "replacement runtime supervisor active" || true
    orchestrator_stage \
        "${_orchestrator_reconfigure_stage_file}" 13 \
        "${_orchestrator_reconfigure_total}" ready ok \
        "zapret reconfigured successfully" || true

    common_cleanup_dir "${_orchestrator_reconfigure_workspace}"
    launcher_status "${_orchestrator_reconfigure_child_pid}"
}

orchestrator_native_stop()
{
    _orchestrator_stop_child="$1"
    _orchestrator_stop_supervisor_daemon="$2"
    _orchestrator_stop_supervisor_monitor="$3"
    _orchestrator_stop_rule_base="$4"
    _orchestrator_stop_rule_max="$5"
    _orchestrator_stop_stage="$6"

    orchestrator_stop_processes \
        "${_orchestrator_stop_supervisor_daemon}" \
        "${_orchestrator_stop_supervisor_monitor}" \
        "${_orchestrator_stop_child}" 5 "${_orchestrator_stop_stage}" || return 1

    orchestrator_stage "${_orchestrator_stop_stage}" 3 3 firewall running \
        "removing divert rules" || return 1
    firewall_remove_rules \
        "${_orchestrator_stop_rule_base}" \
        "${_orchestrator_stop_rule_max}" || return 1

    orchestrator_stage "${_orchestrator_stop_stage}" 3 3 launcher stopped \
        "zapret stopped" || return 1
    echo "zapret is not running (stopped)"
}

orchestrator_native_status()
{
    _orchestrator_status_child="$1"
    _orchestrator_status_monitor="$2"
    _orchestrator_status_rule_base="$3"
    _orchestrator_status_rule_max="$4"
    _orchestrator_status_active_dir="$5"

    if orchestrator_runtime_is_complete \
        "${_orchestrator_status_child}" \
        "${_orchestrator_status_monitor}" \
        "${_orchestrator_status_rule_base}" \
        "${_orchestrator_status_rule_max}" \
        "${_orchestrator_status_active_dir}"; then
        launcher_status "${_orchestrator_status_child}"
        return 0
    fi

    if launcher_is_running "${_orchestrator_status_child}" ||
       supervisor_is_running "${_orchestrator_status_monitor}" ||
       firewall_rules_present \
            "${_orchestrator_status_rule_base}" \
            "${_orchestrator_status_rule_max}"; then
        echo "zapret is in an incomplete runtime state"
        return 2
    fi

    echo "zapret is not running"
    return 1
}

orchestrator_runtime_failure()
{
    _orchestrator_failure_child="$1"
    _orchestrator_failure_supervisor_daemon="$2"
    _orchestrator_failure_supervisor_monitor="$3"
    _orchestrator_failure_rule_base="$4"
    _orchestrator_failure_rule_max="$5"
    _orchestrator_failure_stage="$6"
    _orchestrator_failure_message="$7"

    launcher_stop "${_orchestrator_failure_child}" 1 || return 1
    firewall_remove_rules \
        "${_orchestrator_failure_rule_base}" \
        "${_orchestrator_failure_rule_max}" || return 1
    rm -f \
        "${_orchestrator_failure_supervisor_daemon}" \
        "${_orchestrator_failure_supervisor_monitor}"
    orchestrator_fail_stage \
        "${_orchestrator_failure_stage}" 13 13 supervisor \
        "${_orchestrator_failure_message}"
}
