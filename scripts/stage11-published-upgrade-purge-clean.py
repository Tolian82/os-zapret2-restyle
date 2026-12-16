#!/usr/bin/env python3
"""G11 pre-owner acceptance: REAL published _1 -> _29 pkg upgrade -> purge -> clean.

A single isolated OPNsense 26.7 VM, two immutable published .pkg archives.
The successor is installed by a real LOCAL pkg repository + pkg upgrade,
NOT pkg add -f. The CI-only file:// repo is never an owner/Pages repository.
This must not execute on a real appliance or produce a GUI PASS claim.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
PKGNAME = "os-zapret2-restyle"
OLD = ("0.6.3_1", "eecae7fd21665dd74311323e9359467065663ba6a5662bd0d1c31d847296d0be")
NEW = ("0.6.3_29", "c5ceab0088d22205f46b2260e25e1d93c1500a59d8a19afa7b63b4d8f7f6e852")
ASSETS = ROOT / "dist/g11-published"
CIROOT = Path("/root/g11-acceptance-published")
CATALOG = CIROOT / "catalog"
REPOFILE = Path("/usr/local/etc/pkg/repos/G11PublishedAcceptance.conf")
REPONAME = "G11PublishedAcceptance"
CONFIG = Path("/conf/config.xml")
PURGER = ROOT / "scripts/purge-os-zapret2-restyle.sh"
BACKUPS = Path("/root/zapret2-restyle-purge-backups")
RUNTIME = Path("/usr/local/etc/zapret2")
SERVICE = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh")
REPORT = ROOT / "dist/g11-published-upgrade-purge-clean.json"
SENTINEL = "g11-disposable-published-package"

class Refusal(RuntimeError):
    pass

def need(value, reason):
    if not value:
        raise Refusal(reason)

def command(argv, *, timeout=180, allowed=(0,)):
    try:
        result = subprocess.run(argv, capture_output=True, text=True,
                                timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refusal("COMMAND_EXECUTION_FAILED:" + argv[0]) from exc
    if result.returncode not in allowed:
        # Never print arbitrary command stdout, Config values or filenames.
        name = Path(argv[0]).name
        # Only known literal pkg verbs, never operands or raw stderr.
        verb = (":" + argv[1] if name == "pkg" and len(argv) > 1 and
                argv[1] in ("info", "query", "rquery", "config", "repo", "update", "add", "upgrade", "install") else "")
        raise Refusal("NATIVE_COMMAND_FAILED:" + name + verb +
                      ":rc=" + str(result.returncode))
    return result

def pkg_version():
    present = command(["/usr/sbin/pkg", "info", "-e", PKGNAME],
                      allowed=(0, 1))
    if present.returncode == 1:
        return None
    value = command(["/usr/sbin/pkg", "query", "%v", PKGNAME]).stdout.strip()
    need(bool(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+_[0-9]+", value)),
         "INSTALLED_PACKAGE_VERSION_UNEXPECTED")
    return value

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_manifest(path):
    result = command(["/usr/bin/tar", "-xOf", str(path), "+MANIFEST"])
    try:
        data = json.loads(result.stdout)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise Refusal("PUBLISHED_PKG_MANIFEST_INVALID") from exc
    need(isinstance(data, dict), "PUBLISHED_PKG_MANIFEST_INVALID")
    return data

def package(version, digest):
    path = ASSETS / (PKGNAME + "-" + version + ".pkg")
    need(path.is_file() and not path.is_symlink(), "PUBLISHED_PACKAGE_MISSING:" + version)
    need(sha(path) == digest, "PUBLISHED_PACKAGE_SHA_MISMATCH:" + version)
    data = read_manifest(path)
    need(data.get("name") == PKGNAME and data.get("version") == version and
         data.get("abi") == "FreeBSD:15:amd64" and
         data.get("arch") == "freebsd:15:x86:64",
         "PUBLISHED_PKG_IDENTITY_OR_ABI_MISMATCH:" + version)
    return path

def published_dependency_origins(manifests):
    # The two original SHA-pinned archives, not the current Makefile, own
    # their dependency contract. Never add gmake to the current product.
    result = {}
    for manifest in manifests:
        deps = manifest.get("deps")
        need(isinstance(deps, dict) and deps, "G11_PUBLISHED_DEPS_INVALID")
        for name, item in deps.items():
            need(isinstance(name, str) and
                 re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}", name) and
                 name != PKGNAME and isinstance(item, dict),
                 "G11_PUBLISHED_DEP_INVALID")
            origin = item.get("origin")
            need(isinstance(origin, str) and
                 re.fullmatch(r"[A-Za-z0-9_.+-]+/[A-Za-z0-9_.+-]+", origin),
                 "G11_PUBLISHED_DEP_ORIGIN_INVALID")
            need(name not in result or result[name] == origin,
                 "G11_PUBLISHED_DEP_ORIGIN_CONFLICT")
            result[name] = origin
    return result


def installed_dependency(name, origin):
    result = command(["/usr/sbin/pkg", "query", "%n|%o", name],
                     timeout=20, allowed=(0, 1))
    expected = name + "|" + origin
    if result.returncode == 1 and not result.stdout.strip() and not result.stderr.strip():
        return False
    need(result.returncode == 0 and result.stdout.strip() == expected and
         not result.stderr.strip(), "G11_INSTALLED_DEP_PROVIDER_REFUSED:" + name)
    return True


def prepare_published_dependencies(manifests):
    # Only from execute(), after disposable/fresh admission and immutable
    # archive SHA/ABI checks, before the G11 unsigned local test catalog.
    deps = published_dependency_origins(manifests)
    missing = [name for name in sorted(deps)
               if not installed_dependency(name, deps[name])]
    if missing:
        # Reuse the production builder's qualified official catalog parser.
        # The guest has already refreshed its native catalogs. Do not fetch
        # another catalog implicitly, consult a foreign repository, substitute
        # a differently named provider or modify either immutable archive.
        def refused(name, reason):
            raise Refusal("G11_OFFICIAL_DEP_PROVIDER_REFUSED:" + name + ":class=" + reason)
        candidate = command(["/usr/sbin/pkg", "-o", "REPO_AUTOUPDATE=false",
                             "rquery", "-r", "OPNsense", "%n|%o|%v"],
                            timeout=50, allowed=(0, 1))
        if candidate.returncode != 0 or candidate.stderr.strip():
            refused(missing[0], "CATALOG_QUERY_REFUSED")
        spec = importlib.util.spec_from_file_location(
            "g11_native_provider", ROOT / "scripts/stage2-opnsense-native-provider-preflight.py")
        provider = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(provider)
        try:
            catalog = provider.parse_catalog(candidate.stdout)
        except provider.Refusal:
            refused(missing[0], "CATALOG_INVALID")
        # Only bounded public provider facts and a catalog digest; never
        # print arbitrary pkg output or the complete catalog.
        observed = {name: ("EXACT" if name in catalog and catalog[name]["origin"] == deps[name]
                           else "ORIGIN_MISMATCH" if name in catalog
                           else "ORIGIN_OTHER_NAME" if any(
                               row["origin"] == deps[name] for row in catalog.values())
                           else "NAME_ABSENT") for name in missing}
        print("G11_OFFICIAL_DEP_CATALOG=" + json.dumps({
            "repository": "OPNsense", "count": len(catalog),
            "sha256": hashlib.sha256(candidate.stdout.encode()).hexdigest(),
            "providers": observed}, sort_keys=True), flush=True)
        for name in missing:
            if observed[name] != "EXACT":
                refused(name, observed[name])
    print("G11_PUBLISHED_DEPENDENCIES=" + json.dumps({
        "declared": sorted(deps), "missing": missing,
        "official_repo": "OPNsense"}, sort_keys=True), flush=True)
    if missing:
        command(["/usr/sbin/pkg", "install", "-y", "-r", "OPNsense", *missing],
                timeout=300)
        # A dependency transaction can invalidate stock XML even with a
        # supported Python branch. Reuse the qualified fresh-process gate.
        command(["/usr/bin/env", "ZAPRET2_S14_BOOTSTRAP_PROBE=1",
                 sys.executable, "-B", str(ROOT / "scripts/stage2-opnsense-s14-bootstrap-template.py"),
                 "--qualify-after-bootstrap"], timeout=1100)
        for name in sorted(deps):
            need(installed_dependency(name, deps[name]),
                 "G11_DEP_MISSING_AFTER_OFFICIAL_INSTALL:" + name)
    return missing


def gate():
    need(os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_G11_PUBLISHED_DISPOSABLE") == "1" and
         os.environ.get("ZAPRET2_G01_DISPOSABLE_NATIVE") == "1" and
         os.environ.get("ZAPRET2_PURGE_DISPOSABLE_GUEST") == "1",
         "ONLY_ISOLATED_GITHUB_VM_EXPLICIT_OPTIN")
    need(os.geteuid() == 0 and sys.platform.startswith("freebsd") and
         os.uname().machine == "amd64", "ONLY_ROOT_FREEBSD_AMD64")
    need(command(["/usr/local/sbin/opnsense-version", "-a"]).stdout.strip().startswith("26.7"),
         "OPNSENSE_26_7_REQUIRED")
    need(command(["/usr/sbin/pkg", "config", "ABI"]).stdout.strip() ==
         "FreeBSD:15:amd64", "FREEBSD_15_ABI_REQUIRED")
    guest = command(["/sbin/sysctl", "-n", "kern.vm_guest"]).stdout.strip().lower()
    need(guest not in ("", "none", "unknown"), "NOT_A_DISPOSABLE_VM")
    need(not REPOFILE.exists() and not CIROOT.exists() and not BACKUPS.exists() and
         not REPORT.exists(), "CI_GUEST_NOT_FRESH")
    need(pkg_version() is None and not RUNTIME.exists(), "OLD_PACKAGE_OR_ENGINE_PRESENT")
    need(PURGER.is_file() and not PURGER.is_symlink(), "G01_PURGER_NOT_PRESENT")
    need(ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret") is None,
         "OLD_USER_CONFIG_IN_DISPOSABLE_VM")

def xml():
    root = ET.fromstring(CONFIG.read_bytes())
    need(root.tag == "opnsense", "NATIVE_CONFIG_ROOT_CHANGED")
    return root

def clean_element(elem):
    if elem is None:
        return None
    other = copy.deepcopy(elem)
    for child in other.iter():
        if not (child.text or "").strip():
            child.text = None
        child.tail = None
    return ET.tostring(other, encoding="utf-8")

def other_config(root):
    root = copy.deepcopy(root)
    for revision in root.findall("revision"):
        root.remove(revision)
    firmware = root.find("./system/firmware")
    if firmware is not None:
        for reg in firmware.findall("plugins"):
            firmware.remove(reg)
    zapret = root.find("./OPNsense/Zapret")
    if zapret is not None:
        root.find("./OPNsense").remove(zapret)
    return clean_element(root)

def seed_existing_saved_config():
    # User-visible settings through the native Config API, never a second
    # writer to config.xml. This is disposable-only, NOT an owner command.
    php = r'''
require_once("script/load_phalcon.php");
$c = \OPNsense\Core\Config::getInstance();
$c->lock();
try {
    $root = $c->object();
    if (!isset($root->OPNsense)) $root->addChild("OPNsense");
    if (!isset($root->OPNsense->Zapret)) $root->OPNsense->addChild("Zapret");
    $z = $root->OPNsense->Zapret;
    if (!isset($z->general)) $z->addChild("general");
    $z->general->enabled = "0";
    $z->general->waninterface = "lo0";
    $z->general->divertport = "989";
    $z->general->ports = "65431";
    if (!isset($z->strategy)) $z->addChild("strategy");
    $z->strategy->trafficargs = "--filter-tcp=65431\n--filter-l7=tls\n--lua-desync=pktmod:ip_ttl=23";
    if (!isset($z->hostlist)) $z->addChild("hostlist");
    $z->hostlist->mode = "all";
    $z->hostlist->youtubedomains = "example.org";
    $z->g11Sentinel = "g11-disposable-published-package";
    $c->save();
} finally { $c->unlock(); }
'''
    command(["/usr/local/bin/php", "-r", php], timeout=60)
    node = xml().find("./OPNsense/Zapret")
    need(node is not None and node.findtext("g11Sentinel") == SENTINEL and
         node.findtext("general/enabled") == "0" and
         node.findtext("strategy/trafficargs", "").startswith("--filter-tcp=65431"),
         "EXISTING_SAVED_USER_CONFIGURATION_NOT_SEEDED")

def prepare_file_repository(target):
    # The only package in this isolated CI repo is a copy of the IMMUTABLE
    # GitHub testing release asset. No stable Pages/pkg and no owner repos.
    CATALOG.mkdir(parents=True, mode=0o700)
    shutil.copyfile(target, CATALOG / target.name)
    need(sha(CATALOG / target.name) == NEW[1], "REPO_COPIED_ARCHIVE_CHANGED")
    command(["/usr/sbin/pkg", "repo", str(CATALOG)], timeout=90)
    need((CATALOG / "meta.conf").is_file() and
         (CATALOG / "packagesite.pkg").is_file(),
         "NATIVE_PKG_CATALOG_NOT_CREATED")
    REPOFILE.write_text(
        'G11PublishedAcceptance: {\n' +
        '  url: "file://' + str(CATALOG) + '",\n' +
        '  enabled: yes,\n  signature_type: "none",\n  priority: 90\n}\n',
        encoding="ascii")
    REPOFILE.chmod(0o600)
    command(["/usr/sbin/pkg", "update", "-r", REPONAME, "-f"], timeout=90)

def check_registered():
    root = xml()
    text = root.findtext("./system/firmware/plugins") or ""
    need(PKGNAME in text.split(","), "NATIVE_FIRMWARE_REGISTRATION_MISSING")

def assert_no_capture():
    if command(["/sbin/kldstat", "-q", "-m", "ipfw"], allowed=(0, 1)).returncode == 0:
        rules = command(["/sbin/ipfw", "-q", "list"]).stdout
        need(not any(re.match(r"^\s*(?:190[0-9]{2}|191(?:0[0-9]|[12][0-9]|3[01]))\s+", row)
                     for row in rules.splitlines()), "OWNED_IPFW_PRESENT_BEFORE_START")

def enable_loopback_only_for_running_purge():
    """After upgrade-preservation proof, explicitly enable CI lo0-only service.

    This change belongs ONLY to the disposable guest, not to published owner
    config. The initial upgrade intentionally tests old Enabled=0 unchanged.
    """
    php = r'''
require_once("script/load_phalcon.php");
$c = \OPNsense\Core\Config::getInstance();
$c->lock();
try {
    $z = $c->object()->OPNsense->Zapret;
    if (!isset($z->general) ||
        (string)$z->g11Sentinel !== "g11-disposable-published-package" ||
        (string)$z->general->waninterface !== "lo0" ||
        (string)$z->general->ports !== "65431") exit(74);
    $z->general->enabled = "1";
    $c->save();
} finally { $c->unlock(); }
'''
    command(["/usr/local/bin/php", "-r", php], timeout=60)
    z = xml().find("./OPNsense/Zapret")
    need(z is not None and z.findtext("general/enabled") == "1" and
         z.findtext("general/waninterface") == "lo0" and
         z.findtext("general/ports") == "65431",
         "G11_DISPOSABLE_LOOPBACK_ENABLED_STATE_MISMATCH")


def exercise_running_on_loopback():
    # Real upstream, native service, original FD9, only lo0:65431; no WAN
    # DPI bypass is claimed. The G01 test already used this safe profile.
    # Native first-setup MUST use the same transaction+FD9 path as GUI:
    # stock pkg can render a template-only /usr/local/etc/zapret2 directory.
    # Direct low-level setup.sh correctly refuses that valid initial state.
    setup = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/setup_transaction.sh")
    need(setup.is_file() and not setup.is_symlink(),
         "NATIVE_TRANSACTIONAL_UPSTREAM_INSTALLER_MISSING")
    native_setup = subprocess.run(
        ["/bin/sh", str(setup), "install", "v1.0.7"],
        capture_output=True, text=True, timeout=360, check=False)
    if native_setup.returncode:
        # No Config contents, tokens, hostnames or raw command output in CI.
        observed = (native_setup.stdout + native_setup.stderr).lower()
        rules = (
            ("could not obtain bol-van/zapret2 releases", "GITHUB_RELEASES_UNAVAILABLE"),
            ("no cached stable bol-van", "GITHUB_RELEASES_CACHE_UNAVAILABLE"),
            ("stable bol-van/zapret2 release not found", "UNEXPECTED_STABLE_TAG"),
            ("stock freebsd repository is enabled", "FOREIGN_FREEBSD_REPO_ENABLED"),
            ("legacy freebsd repository backup remains", "LEGACY_FREEBSD_REPO_BACKUP"),
            ("missing opnsense package", "MISSING_NATIVE_DEPENDENCY"),
            ("an incomplete or unknown state", "INCOMPLETE_NATIVE_OWNER"),
            ("zapret service is in an incomplete or unknown state", "INCOMPLETE_NATIVE_OWNER"),
            ("original git", "GIT_RESOURCE_GUARD_REFUSED"),
            ("could not install", "RUNTIME_BUILD_FAILED"),
            ("incomplete or foreign upstream path", "DIRECT_SETUP_TEMPLATE_GUARD"),
        )
        matches = [label for phrase, label in rules if phrase in observed]
        # Source is a fully synthetic disposable CI guest; emit ONLY bounded
        # product-generated ERROR lines. Never print Config, runtime, tokens,
        # user domains or arbitrary subprocess output.
        errors = []
        for raw in (native_setup.stdout + "\n" + native_setup.stderr).splitlines():
            line = raw.strip()
            if not line.startswith("ERROR:"):
                continue
            if (len(line) <= 220 and re.fullmatch(r"[A-Za-z0-9 _./:(),;=+-]+", line)):
                errors.append(line)
        print("G11_NATIVE_SETUP_FIXED_ERRORS=" +
              json.dumps(errors[:3], ensure_ascii=True), flush=True)
        raise Refusal("EXACT_NATIVE_RUNTIME_SETUP_REFUSED:rc=" +
                      str(native_setup.returncode) +
                      ":class=" + (matches[0] if matches else "UNCLASSIFIED"))
    engine = RUNTIME / "binaries/my/dvtws2"
    need(engine.is_file() and os.access(engine, os.X_OK), "NATIVE_ENGINE_NOT_BUILT")
    need(SERVICE.is_file() and not SERVICE.is_symlink(), "INSTALLED_SERVICE_MISSING")
    enable_loopback_only_for_running_purge()
    started = subprocess.run([str(SERVICE), "start"], capture_output=True,
                             text=True, timeout=180, check=False)
    if started.returncode:
        # Only fixed, sanitized native ERROR lines; no user data or arbitrary
        # strategy/Config dump, and never treat an error as success.
        errors = []
        for raw in (started.stdout + "\n" + started.stderr).splitlines():
            line = raw.strip()
            if (line.startswith("ERROR:") and len(line) <= 220 and
                    re.fullmatch(r"[A-Za-z0-9 _./:(),;=+-]+", line)):
                errors.append(line)
        print("G11_NATIVE_SERVICE_START_FIXED_ERRORS=" +
              json.dumps(errors[:3], ensure_ascii=True), flush=True)
        raise Refusal("G11_REAL_LOOPBACK_SERVICE_START_REFUSED:rc=" +
                      str(started.returncode))
    check = command([str(SERVICE), "status"], timeout=30)
    need("zapret is running" in check.stdout, "SERVICE_NOT_ACTUALLY_RUNNING")
    pid = Path("/var/run/dvtws2.pid")
    need(pid.is_file() and pid.read_text().strip().isdecimal(), "REAL_ENGINE_PID_MISSING")
    rules = command(["/sbin/ipfw", "-q", "list"]).stdout
    need(any(re.match(r"^\s*0*19000\s+", row) and "divert 989" in row and
             "65431" in row and "lo0" in row for row in rules.splitlines()),
         "LOOPBACK_SCOPED_RULE_NOT_INSTALLED")

def exercise_purge():
    before = CONFIG.read_bytes()
    dry = command(["/bin/sh", str(PURGER), "--dry-run"], timeout=90)
    need("DRY RUN:" in dry.stdout and CONFIG.read_bytes() == before,
         "G01_DRY_RUN_MUTATED_CONFIG")
    done = command(["/bin/sh", str(PURGER), "--purge", "--yes-disposable"], timeout=300)
    need("PURGE COMPLETE" in done.stdout and "POSTCHECK:" in done.stdout,
         "G01_COMPLETE_POSTCHECK_MISSING")
    need(pkg_version() is None and xml().find("./OPNsense/Zapret") is None,
         "G01_STALE_PKG_OR_SAVED_USER_CONFIG")
    need(not RUNTIME.exists() and not SERVICE.exists() and
         not Path("/var/run/dvtws2.pid").exists(),
         "G01_STALE_ENGINE_SERVICE_OR_PID")
    need(REPOFILE.exists(), "G01_REMOVED_FOREIGN_DISPOSABLE_REPO")
    copies = list(BACKUPS.glob("config-*.xml"))
    need(len(copies) == 1 and sha(copies[0]) == hashlib.sha256(before).hexdigest() and
         stat.S_IMODE(copies[0].stat().st_mode) == 0o600,
         "G01_PRIVATE_CONFIG_BACKUP_MISSING_OR_ALTERED")
    assert_no_capture()

def verify_clean_defaults():
    root = xml()
    z = root.find("./OPNsense/Zapret")
    need(z is not None and z.find("g11Sentinel") is None, "G11_PREVIOUS_CONFIG_REAPPEARED")
    domains = (z.findtext("hostlist/youtubedomains") or "").strip().splitlines()
    need(domains == ["youtube.com", "googlevideo.com", "yt.be", "youtu.be",
                     "ytimg.com", "youtubei.googleapis.com", "youtube.googleapis.com",
                     "youtube-nocookie.com", "ggpht.com", "ssl.gstatic.com"],
         "CLEAN_INITIAL_TEN_DOMAINS_MISMATCH")
    strategy = z.findtext("strategy/trafficargs") or ""
    need(strategy.count("--new") == 1 and "--filter-tcp=80,443" in strategy and
         "--filter-udp=443" in strategy and
         "--lua-desync=fake:blob=fake_default_quic:repeats=5" in strategy and
         "--blob=http_iana_org" in strategy,
         "CLEAN_INITIAL_TCP_QUIC_PROFILE_MISMATCH")
    need((z.findtext("general/waninterface") or "") == "" and
         (z.findtext("general/enabled") or "0") == "0",
         "CLEAN_INITIAL_WAN_OR_ENABLED_UNSAFE")
    check_registered()
    assert_no_capture()

def execute():
    gate()
    older = package(*OLD)
    newer = package(*NEW)
    # Resolve the original published manifests before exposing the local
    # catalog. No changed archive, force-dependency bypass or pkg:add retry.
    prepare_published_dependencies([read_manifest(older), read_manifest(newer)])
    gate()
    # Run only native commands against the two SHA-pinned published bytes.
    prepare_file_repository(newer)
    command(["/usr/sbin/pkg", "add", "-f", str(older)], timeout=200)
    need(pkg_version() == OLD[0], "OLD_PUBLISHED_STABLE_NOT_INSTALLED")
    check_registered()
    seed_existing_saved_config()
    original = xml()
    old_user = clean_element(original.find("./OPNsense/Zapret"))
    foreign = other_config(original)
    assert_no_capture()
    # This is the real stock repo-driven pkg UPGRADE path, not pkg add -f.
    command(["/usr/sbin/pkg", "upgrade", "-y", "-r", REPONAME, PKGNAME],
            timeout=250)
    need(pkg_version() == NEW[0], "STOCK_PKG_UPGRADE_DID_NOT_SELECT_NEW_RELEASE")
    upgraded = xml()
    need(clean_element(upgraded.find("./OPNsense/Zapret")) == old_user,
         "STOCK_UPGRADE_OVERWROTE_EXISTING_USER_CONFIG")
    need(other_config(upgraded) == foreign, "STOCK_UPGRADE_MODIFIED_FOREIGN_CONFIG")
    check_registered()
    assert_no_capture()
    print("PASS_G11_PUBLISHED_STOCK_PKG_UPGRADE_WITH_USER_CONFIG=1", flush=True)

    # After verifying the existing installation, test its actual full purge.
    exercise_running_on_loopback()
    exercise_purge()
    need(other_config(xml()) == foreign, "G01_PURGE_CHANGED_FOREIGN_CONFIG")
    print("PASS_G11_PUBLISHED_RUNNING_FULL_PURGE=1", flush=True)

    # Clean again, from the VERY SAME published package via stock pkg repo.
    command(["/usr/sbin/pkg", "install", "-y", "-r", REPONAME, PKGNAME],
            timeout=250)
    need(pkg_version() == NEW[0], "CLEAN_REINSTALL_PACKAGE_VERSION_MISMATCH")
    verify_clean_defaults()
    need(other_config(xml()) == foreign,
         "G11_CLEAN_REINSTALL_CHANGED_FOREIGN_CONFIG")
    need(sha(older) == OLD[1] and sha(newer) == NEW[1] and
         sha(CATALOG / newer.name) == NEW[1],
         "PHYSICAL_PUBLISHED_ARCHIVES_CHANGED_DURING_ACCEPTANCE")
    result = {
        "schema": 1, "status": "PASS_G11_EXACT_PUBLISHED_UPGRADE_PURGE_CLEAN",
        "source_old": "v0.6.3_1", "source_new": "v0.6.3_29",
        "published_old_pkg_sha256": OLD[1],
        "published_new_pkg_sha256": NEW[1],
        "official_opnsense_abi": "FreeBSD:15:amd64",
        "old_exact_published_pkg_installed": True,
        "real_file_pkg_repository_upgrade": True,
        "existing_user_and_foreign_config_preserved": True,
        "real_runtime_loopback_fd9_ipfw": True,
        "real_native_full_purge_after_upgrade": True,
        "foreign_ci_repo_not_purged": True,
        "original_config_private_backup_verified": True,
        "same_published_package_clean_reinstall_from_catalog": True,
        "clean_initial_domains_and_tcp_quic_strategy": True,
        "no_auto_wan_or_service_start": True,
        "owner_appliance_modified": False,
        "browser_firmware_gui_tested": False,
        "real_wan_dpi_or_voice_media_tested": False,
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    REPOFILE.unlink()
    print("G11_EXACT_PUBLISHED_ACCEPTANCE=" + json.dumps(result, sort_keys=True),
          flush=True)

def self_test():
    assert re.fullmatch(r"[0-9a-f]{64}", OLD[1])
    assert re.fullmatch(r"[0-9a-f]{64}", NEW[1])
    assert OLD[0] != NEW[0] and OLD[1] != NEW[1]
    assert "G11PublishedAcceptance" not in "Zapret2Restyle"
    assert pkg_version.__name__ == "pkg_version"
    assert OLD[0] == "0.6.3_1" and NEW[0] == "0.6.3_29"
    from unittest.mock import patch
    for verb in ("repo", "update", "add", "upgrade", "install", "unknown-private-verb"):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 1, "private stdout", "private stderr")):
            try:
                command(["/usr/sbin/pkg", verb, "private operand"])
            except Refusal as error:
                suffix = ":" + verb if verb != "unknown-private-verb" else ""
                assert str(error) == "NATIVE_COMMAND_FAILED:pkg" + suffix + ":rc=1"
            else:
                raise AssertionError("failed pkg command accepted")
    # Portable contract: manifest-based missing-provider admission, no
    # installation on mismatch, no generic/foreign package fallback.
    from contextlib import redirect_stdout
    from io import StringIO
    old = {"deps": {"gmake": {"origin": "devel/gmake"},
                    "python313": {"origin": "lang/python313"}}}
    new = {"deps": {"python313": {"origin": "lang/python313"}}}
    def run_case(case):
        calls = []
        installed = {"python313": "lang/python313"}
        if case == "already-installed":
            installed["gmake"] = "devel/gmake"
        if case == "wrong-installed":
            installed["gmake"] = "foreign/gmake"
        def fake(argv, **kwargs):
            calls.append(argv)
            if argv[0] == "/usr/bin/env":
                assert case != "already-installed"
                assert argv[-1] == "--qualify-after-bootstrap"
                if case == "bootstrap-fail":
                    raise Refusal("MOCK_STOCK_REFUSAL")
                return subprocess.CompletedProcess(argv, 0, "", "")
            assert argv[0] == "/usr/sbin/pkg"
            if argv[1] == "query":
                name = argv[-1]
                if name in installed:
                    return subprocess.CompletedProcess(argv, 0, name + "|" + installed[name] + "\n", "")
                return subprocess.CompletedProcess(argv, 1, "", "db error" if case == "db-error" else "")
            if "rquery" in argv:
                assert argv == ["/usr/sbin/pkg", "-o", "REPO_AUTOUPDATE=false",
                                "rquery", "-r", "OPNsense", "%n|%o|%v"]
                rows = [f"fixture-{i}|devel/fixture-{i}|1.0" for i in range(700)]
                rows.append("python313|lang/python313|3.13.18")
                if case not in ("catalog-missing", "catalog-renamed"):
                    rows.append("gmake|" + ("foreign/gmake" if case == "wrong-catalog" else "devel/gmake") + "|4.4.1")
                if case == "catalog-renamed":
                    rows.append("other-gmake|devel/gmake|4.4.1")
                if case == "catalog-duplicate":
                    rows.append("gmake|devel/gmake|4.4.2")
                if case == "catalog-short":
                    rows = rows[-2:]
                return subprocess.CompletedProcess(argv, 1 if case == "catalog-error" else 0,
                    "\n".join(rows) + "\n", "private warning" if case == "catalog-stderr" else "")
            assert argv == ["/usr/sbin/pkg", "install", "-y", "-r", "OPNsense", "gmake"]
            if case != "install-unproven":
                installed["gmake"] = "devel/gmake"
            return subprocess.CompletedProcess(argv, 0, "", "")
        with patch(__name__ + ".command", side_effect=fake), redirect_stdout(StringIO()) as output:
            try:
                missing = prepare_published_dependencies([old, new])
            except Refusal as error:
                assert case not in ("success", "already-installed")
                expected = {"catalog-missing": "NAME_ABSENT", "catalog-renamed": "ORIGIN_OTHER_NAME",
                            "wrong-catalog": "ORIGIN_MISMATCH", "catalog-duplicate": "CATALOG_INVALID",
                            "catalog-short": "CATALOG_INVALID", "catalog-stderr": "CATALOG_QUERY_REFUSED",
                            "catalog-error": "CATALOG_QUERY_REFUSED"}.get(case)
                if expected:
                    assert str(error) == "G11_OFFICIAL_DEP_PROVIDER_REFUSED:gmake:class=" + expected
                    assert "private warning" not in output.getvalue()
                    assert "fixture-" not in output.getvalue()
            else:
                assert case in ("success", "already-installed")
                assert missing == (["gmake"] if case == "success" else [])
        writes = [a for a in calls if a[0] == "/usr/bin/env" or a[1] == "install"]
        assert len(writes) == (2 if case in ("success", "bootstrap-fail", "install-unproven") else 0)
    for case in ("success", "already-installed", "wrong-installed", "db-error",
                 "catalog-missing", "wrong-catalog", "catalog-renamed", "catalog-duplicate",
                 "catalog-short", "catalog-stderr", "catalog-error", "bootstrap-fail", "install-unproven"):
        run_case(case)
    for invalid in ({}, {"deps": {"--force": {"origin": "devel/gmake"}}},
                    {"deps": {"gmake": {"origin": "../bad/extra"}}},
                    {"deps": {"gmake": {"origin": "foreign/gmake"}}}):
        with patch(__name__ + ".command") as untouched:
            try:
                prepare_published_dependencies([old, invalid])
            except Refusal:
                untouched.assert_not_called()
            else:
                raise AssertionError("invalid or conflicting manifest accepted")
    print("PASS_G11_PUBLISHED_DEPENDENCY_PREFLIGHT=17/17")
    print("PASS_G11_PUBLISHED_SOURCE_SHAPES=1")

if __name__ == "__main__":
    if sys.argv == [sys.argv[0], "--self-test"]:
        self_test()
    elif len(sys.argv) == 1:
        try:
            execute()
        except (Refusal, ET.ParseError, OSError) as error:
            print("G11_PUBLISHED_ACCEPTANCE_REFUSED=" + type(error).__name__ +
                  ":" + (str(error) if isinstance(error, Refusal) else "native preflight"),
                  file=sys.stderr)
            sys.exit(2)
    else:
        sys.exit("Usage: stage11-published-upgrade-purge-clean.py [--self-test]")
