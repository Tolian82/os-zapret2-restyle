#!/bin/sh
# Bundle signed FreeBSD curl privately; pinned release inputs must match.
set -eu

# Optional fixed progress markers for the disposable native builder only.
# No command, timeout, repository, signature or pin policy changes.
ci_progress() {
    if [ "${ZAPRET2_CURL_CI_PROGRESS:-0}" = 1 ]; then
        printf 'CURL_CI_PROGRESS=%s\n' "$1" >&2
    fi
}

DEST=${1:?usage: build-curl-impersonate.sh DEST}
command -v pkg >/dev/null 2>&1 || { echo 'ERROR: pkg is required' >&2; exit 1; }
command -v sha256 >/dev/null 2>&1 || { echo 'ERROR: sha256 is required' >&2; exit 1; }
# Qualified native builder passes this exact version from compatibility.json.
# Exploratory historical callers may omit it, but cannot publish a release.
PINNED_VERSION=${ZAPRET2_CURL_PIN_VERSION:-}
if [ -n "${PINNED_VERSION}" ]; then
    printf '%s\n' "${PINNED_VERSION}" |
        LC_ALL=C grep -Eq '^[0-9A-Za-z][0-9A-Za-z._,+~$-]{0,127}$' || {
        echo 'ERROR: invalid curl pin version' >&2
        exit 1
    }
fi

TMP=$(mktemp -d /tmp/restyle-curl-impersonate.XXXXXX)
trap 'rm -rf "${TMP}"' EXIT HUP INT TERM
mkdir -p "${TMP}/repos" "${TMP}/packages" "${TMP}/root"

# CI-only transport selection. Both configurations require the very same
# official FreeBSD fingerprints, ABI and latest branch. No fallback on
# signature failure and no change to default production SRV transport.
if [ "${ZAPRET2_CURL_CI_DIRECT:-0}" = 1 ]; then
    [ "${GITHUB_ACTIONS:-}" = true ] &&
        [ "${ZAPRET2_NATIVE_BUILD_CI:-}" = 1 ] || {
        echo 'ERROR: direct curl catalog route is disposable CI only' >&2
        exit 1
    }
    # Keep package database and cache isolated from the guest system.
    mkdir -p "${TMP}/db" "${TMP}/cache"
    export PKG_DBDIR="${TMP}/db" PKG_CACHEDIR="${TMP}/cache"
    export FETCH_TIMEOUT=30 FETCH_RETRY=2
    export REPO_AUTOUPDATE=no
    ci_progress route-direct
cat > "${TMP}/repos/FreeBSD.conf" <<'CONFIG'
FreeBSD: {
  url: "https://pkg.FreeBSD.org/${ABI}/latest",
  mirror_type: "none",
  signature_type: "fingerprints",
  fingerprints: "/usr/share/keys/pkg",
  enabled: yes
}
CONFIG
else
    ci_progress route-srv
cat > "${TMP}/repos/FreeBSD.conf" <<'CONFIG'
FreeBSD: {
  url: "pkg+https://pkg.FreeBSD.org/${ABI}/latest",
  mirror_type: "srv",
  signature_type: "fingerprints",
  fingerprints: "/usr/share/keys/pkg",
  enabled: yes
}
CONFIG
fi

# FreeBSD latest package metadata may target a newer 15.x userland.
# Permit OSVERSION drift only for signed catalog access and package fetch;
# the fetched binary must still actually run on the 15.0 appliance/CI.
ci_progress catalog-update
IGNORE_OSVERSION=yes pkg -o REPOS_DIR="${TMP}/repos" update -f -r FreeBSD
ci_progress catalog-query
# Signed repository metadata carries the semantic version. FreeBSD archive
# names may append a repository-specific ~N$build suffix: do not mistake
# that filename suffix for the pkg version. SHA-256 still pins exact bytes.
CATALOG_VERSION=$(IGNORE_OSVERSION=yes pkg -o REPOS_DIR="${TMP}/repos" \
    rquery -r FreeBSD '%v' curl-impersonate)
printf '%s\n' "${CATALOG_VERSION}" |
    LC_ALL=C grep -Eq '^[0-9A-Za-z][0-9A-Za-z._,+~$-]{0,127}$' || {
    echo 'ERROR: curl-impersonate signed catalog version invalid or missing' >&2
    exit 1
}
if [ -n "$PINNED_VERSION" ] &&
   [ "$CATALOG_VERSION" != "$PINNED_VERSION" ]; then
    if [ "${ZAPRET2_CURL_SIGNED_DISCOVERY:-0}" = 1 ]; then
        ci_progress discovery-fetch
        # Observational signed-source probe in the existing disposable CI.
        # The required manifest pin still refuses any different ELF.
        if IGNORE_OSVERSION=yes pkg -o REPOS_DIR="$TMP/repos" \
            fetch -y -r FreeBSD -o "$TMP/packages" curl-impersonate; then
            PROBE_PACKAGE=$(find "$TMP/packages" -type f \
                -name 'curl-impersonate-*.pkg' | head -n 1)
            if [ -n "$PROBE_PACKAGE" ] && [ -f "$PROBE_PACKAGE" ]; then
                mkdir -p "$TMP/probe"
                if tar -xf "$PROBE_PACKAGE" -C "$TMP/probe"; then
                    PROBE_ROOT="$TMP/probe/usr/local"
                    PROBE_ELF="$PROBE_ROOT/bin/curl-impersonate"
                    if [ -f "$PROBE_ELF" ]; then
                        PROBE_PACKAGE_SHA=$(sha256 -q "$PROBE_PACKAGE")
                        PROBE_ELF_SHA=$(sha256 -q "$PROBE_ELF")
                        PROBE_PROFILE=$(find "$PROBE_ROOT/bin" -type f -name 'curl_chrome[0-9]*' |
                            sed -n 's|.*/curl_\(chrome[0-9][0-9]*\)$|\1|p' |
                            awk '{v=$0; sub(/^chrome/, "", v); print v " " $0}' |
                            sort -nr | head -n 1 | awk '{print $2}')
                        if printf '%s\n%s\n' "$PROBE_PACKAGE_SHA" "$PROBE_ELF_SHA" |
                            LC_ALL=C grep -Eqv '^[a-f0-9]{64}$'; then
                            echo 'CURL_SIGNED_LATEST_OBSERVATION=invalid-hash' >&2
                        elif [ -n "$PROBE_PROFILE" ]; then
                            echo "CURL_SIGNED_LATEST_OBSERVATION=unqualified version=$CATALOG_VERSION source_pkg_sha256=$PROBE_PACKAGE_SHA elf_sha256=$PROBE_ELF_SHA chrome_profile=$PROBE_PROFILE" >&2
                        fi
                    fi
                fi
            fi
        fi
    fi
    echo "ERROR: pinned curl-impersonate $PINNED_VERSION unavailable (got $CATALOG_VERSION)" >&2
    exit 1
fi
# Optional cache for the exact policy-pinned raw archive only, never a
# repository database, signature, extracted program or installed state.
CI_CACHE=${ZAPRET2_CURL_CI_CACHE_DIR:-}
CI_SHA=${ZAPRET2_CURL_CI_ARCHIVE_SHA:-}
# Preserve pkg's actual relative archive path, not an assumed All/ layout.
# The path must be unique, regular, safe and match the qualified byte pin.
cache_archive_relative() {
    cache_base=$1
    cache_kind=$2
    [ -d "$cache_base" ] && [ ! -L "$cache_base" ] || {
        echo "ERROR: CI $cache_kind archive root invalid" >&2
        return 1
    }
    cache_paths=$(find "$cache_base" -type f -name 'curl-impersonate-*.pkg') || return 1
    cache_count=$(printf '%s\n' "$cache_paths" | awk 'NF { n++ } END { print n+0 }')
    [ "$cache_count" -eq 1 ] || {
        echo "ERROR: CI $cache_kind archive count=$cache_count expected=1" >&2
        return 1
    }
    cache_rel=${cache_paths#"$cache_base"/}
    printf '%s\n' "$cache_rel" |
        LC_ALL=C grep -Eq '^([0-9A-Za-z_][0-9A-Za-z._,+~$-]*/)*curl-impersonate-[0-9A-Za-z._,+~$-]+\.pkg$' || {
        echo "ERROR: CI $cache_kind archive relative path invalid" >&2
        return 1
    }
    [ -f "$cache_base/$cache_rel" ] && [ ! -L "$cache_base/$cache_rel" ] || return 1
    if [ "$cache_kind" = cached ]; then
        [ -z "$(find "$cache_base" ! -type d ! -type f -print)" ] &&
            [ "$(find "$cache_base" -type f | wc -l | tr -d ' ')" = 1 ] || {
            echo 'ERROR: CI cached archive contains unexpected objects' >&2
            return 1
        }
    fi
    cache_actual_sha=$(sha256 -q "$cache_base/$cache_rel") || return 1
    [ "$cache_actual_sha" = "$CI_SHA" ] || {
        echo "ERROR: CI $cache_kind archive pin mismatch: actual=$cache_actual_sha" >&2
        return 1
    }
    echo "CURL_CI_ARCHIVE_PATH=$cache_rel" >&2
    printf '%s\n' "$cache_rel"
}
if [ -n "$CI_CACHE" ] || [ -n "$CI_SHA" ]; then
    [ "${ZAPRET2_CURL_CI_DIRECT:-0}" = 1 ] &&
        [ "${GITHUB_ACTIONS:-}" = true ] &&
        [ "${ZAPRET2_NATIVE_BUILD_CI:-}" = 1 ] &&
        [ -n "$PINNED_VERSION" ] && [ -n "$CI_CACHE" ] &&
        printf '%s\n' "$CI_SHA" | LC_ALL=C grep -Eq '^[a-f0-9]{64}$' || {
        echo 'ERROR: invalid pinned CI cache context' >&2
        exit 1
    }
    [ ! -L "$CI_CACHE" ] || exit 1
    if [ -e "$CI_CACHE" ]; then
        CACHE_REL=$(cache_archive_relative "$CI_CACHE" cached) || exit 1
        mkdir -p "$(dirname "$TMP/packages/$CACHE_REL")"
        cp "$CI_CACHE/$CACHE_REL" "$TMP/packages/$CACHE_REL"
        ci_progress cache-seeded
    else
        ci_progress cache-miss
    fi
fi
ci_progress package-fetch
if [ "${ZAPRET2_CURL_CI_DIRECT:-0}" = 1 ]; then
    # Always invoke pkg against the freshly verified signed catalog. The
    # existing mirror output path lets pkg reuse identical local bytes.
    IGNORE_OSVERSION=yes pkg -o REPOS_DIR="$TMP/repos" fetch -U -y -r FreeBSD -o "$TMP/packages" curl-impersonate
else
    IGNORE_OSVERSION=yes pkg -o REPOS_DIR="$TMP/repos" fetch -y -r FreeBSD -o "$TMP/packages" curl-impersonate
fi
ci_progress package-extract

if [ -n "$CI_CACHE" ]; then
    FETCH_REL=$(cache_archive_relative "$TMP/packages" fetched) || exit 1
    PKG_FILE="$TMP/packages/$FETCH_REL"
    if [ ! -e "$CI_CACHE" ]; then
        mkdir "$CI_CACHE"
        mkdir -p "$(dirname "$CI_CACHE/$FETCH_REL")"
        cp "$PKG_FILE" "$CI_CACHE/$FETCH_REL"
    else
        [ "$FETCH_REL" = "$CACHE_REL" ] || {
            echo 'ERROR: CI cached and fetched archive path mismatch' >&2
            exit 1
        }
    fi
    ci_progress cache-archive-verified
else
    PKG_FILE=$(find "${TMP}/packages" -type f -name 'curl-impersonate-*.pkg' | head -n 1)
fi
[ -n "${PKG_FILE}" ] && [ -f "${PKG_FILE}" ] || {
    echo 'ERROR: signed FreeBSD latest curl-impersonate package not found' >&2
    exit 1
}
tar -xf "${PKG_FILE}" -C "${TMP}/root"
ROOT="${TMP}/root/usr/local"
BIN="${ROOT}/bin/curl-impersonate"
[ -f "${BIN}" ] || { echo 'ERROR: private curl binary missing' >&2; exit 1; }
[ -x "${BIN}" ] || { echo 'ERROR: private curl binary is not executable' >&2; exit 1; }

# Select a concrete Chrome wrapper shipped by the actual package. Never pin
# a browser version; this is a package-local discovery, not a network fallback.
PROFILE=$(find "${ROOT}/bin" -type f -name 'curl_chrome[0-9]*' |
    sed -n 's|.*/curl_\(chrome[0-9][0-9]*\)$|\1|p' |
    awk '{v=$0; sub(/^chrome/, "", v); print v " " $0}' |
    sort -nr | head -n 1 | awk '{print $2}')
[ -n "${PROFILE}" ] || {
    echo 'ERROR: FreeBSD curl-impersonate has no supported Chrome wrapper' >&2
    exit 1
}
LICENSE_DIR=$(find "${ROOT}/share/licenses" -mindepth 1 -maxdepth 1 -type d -name 'curl-impersonate-*' | head -n 1)
[ -n "${LICENSE_DIR}" ] || { echo 'ERROR: curl-impersonate licenses are missing' >&2; exit 1; }

# The signed pkg catalogue, not the archive filename's build suffix, owns
# semantic version. Exact fetched archive identity is separately SHA-pinned.
VERSION="${CATALOG_VERSION}"
ABI=$(pkg config abi)
ci_progress binary-probe
VERSION_OUT=$("${BIN}" -V)
printf '%s\n' "${VERSION_OUT}" | grep -q 'HTTP3' || {
    echo 'ERROR: private curl does not advertise HTTP3 support' >&2
    exit 1
}
printf '%s\n' "${VERSION_OUT}" | grep -Eiq '^Protocols:.*(^|[[:space:]])https([[:space:]]|$)' || {
    echo 'ERROR: private curl does not advertise HTTPS support' >&2
    exit 1
}
ci_progress bundle-copy
rm -rf "${DEST}"
mkdir -p "${DEST}/bin" "${DEST}/licenses"
cp "${BIN}" "${DEST}/bin/curl-impersonate"
chmod 755 "${DEST}/bin/curl-impersonate"
cp -R "${LICENSE_DIR}/." "${DEST}/licenses/"
printf '%s\n' "${PROFILE}" > "${DEST}/CHROME_PROFILE"
printf '%s\n' "${VERSION}" > "${DEST}/UPSTREAM_VERSION"
printf '%s\n' "${ABI}" > "${DEST}/FREEBSD_ABI"
sha256 -q "${PKG_FILE}" > "${DEST}/SOURCE_PKG_SHA256"
sha256 -q "${DEST}/bin/curl-impersonate" > "${DEST}/BINARY_SHA256"
echo "==> signed FreeBSD curl-impersonate: version=${VERSION}, profile=${PROFILE}, pinned=$([ -n "${PINNED_VERSION}" ] && echo yes || echo no)"
echo "==> source pkg SHA256: $(cat "${DEST}/SOURCE_PKG_SHA256")"
ci_progress complete
