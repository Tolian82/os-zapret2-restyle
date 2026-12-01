#!/usr/bin/env python3
"""Single official OPNsense Mk/plugins.mk package engine; source-only Stage 2.

Safety: this builder is for *qualified isolated OPNsense 26.7 CI* until the
real installed successor/lifecycle acceptance is complete. It does not install
the built product package or authorize publication. Never run on owner device.
"""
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
import tempfile
from stage2_source_revision import revision_from_makefile, version_from_file

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
VERSION = version_from_file()
REVISION = revision_from_makefile()
NAME = "os-zapret2-restyle"
POLICY_DEST = "share/zapret2-restyle/compatibility.json"
PROJECT_URL = "https://github.com/Tolian82/os-zapret2-restyle"
EXPECTED_ROLES = ("python-runtime", "engine-build-make", "engine-build-pkgconf",
                  "engine-runtime-luajit", "setup-git", "setup-json",
                  "private-trust-CA", "domain-policy-idna")
HOOKS = {"+PRE_INSTALL": "pre-install", "+POST_INSTALL": "post-install",
         "+PRE_DEINSTALL": "pre-deinstall", "+POST_DEINSTALL": "post-deinstall"}
SERVICE = "opnsense/scripts/OPNsense/Zapret/zapret_service.sh"
PURGE_SCRIPT = "opnsense/share/zapret2-restyle/purge-os-zapret2-restyle.sh"
BINARY = "libexec/zapret2-restyle/curl-impersonate/bin/curl-impersonate"
LAUNCHER = "libexec/zapret2-restyle/run-curl-impersonate.sh"


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, HERE / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


private = load_module("stage2-opnsense-native-private-source.py", "signed_private")
provider = load_module("stage2-opnsense-native-provider-preflight.py",
                       "native_provider")
compat = load_module("validate-compatibility.py", "single_compatibility_policy")
# Historical Stage 0/2 witness modules retain old version/revision fixtures.
# The production builder must bind BOTH project identity components from the
# canonical root VERSION and Makefile before reusing their strict primitives.
private.old.VERSION = VERSION
private.old.REVISION = REVISION
provider.mk.VERSION = VERSION
provider.mk.REVISION = REVISION


class Refusal(Exception):
    pass


def need(ok, reason):
    if not ok:
        raise Refusal(reason)


def command(args, timeout=300):
    try:
        p = subprocess.run(args, capture_output=True, check=False,
                           timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        raise Refusal("NATIVE_COMMAND_FAILED_OR_TIMEOUT:" + args[0]) from None
    need(p.returncode == 0,
         "NATIVE_COMMAND_REFUSED:" + args[0] + ":rc=" + str(p.returncode) +
         ":" + p.stderr[-400:].decode("utf-8", "replace"))
    return p.stdout


def git_head():
    expected = os.environ.get("ZAPRET2_NATIVE_PROJECT_SHA", "")
    need(re.fullmatch(r"[a-f0-9]{40}", expected) is not None,
         "CI_EXACT_PROJECT_SHA_REQUIRED")
    need(expected == os.environ.get("ZAPRET2_STAGE0_PROJECT_SHA"),
         "INDEPENDENT_PROJECT_SHA_BOUNDARIES_MISMATCH")
    private.old.source_identity()  # also binds project revision and official name
    private.tracked_file(ROOT / "src" / SERVICE, "100755")
    private.tracked_file(ROOT / "scripts" / "build-curl-impersonate.sh", "100755")
    for n in private.LAUNCHERS:
        private.tracked_file(ROOT / "scripts" / n, "100755")
    need(not command(["git", "-c", "safe.directory=" + str(ROOT), "-C",
                      str(ROOT), "status", "--porcelain", "--untracked-files=no"]),
         "SOURCE_CHECKOUT_HAS_UNCOMMITTED_CHANGES")
    return expected


def validated_policy():
    policy = compat.load(ROOT / "compatibility.json")
    compat.validate(policy, ROOT)
    return policy


def qualified_target(py=None):
    """Match real product, pkg ABI, CPU and observed Python to one policy."""
    policy = validated_policy()
    product = provider.command("opnsense-version", "-a")
    abi = provider.command("pkg", "config", "ABI")
    cpu = os.uname().machine
    if py is None:
        py = private.old.qualify_python_provider()
    report = compat.check_target(policy, product, abi, cpu,
                                 py["python_runtime"].removeprefix("Python "))
    need(report["native_lifecycle_acceptance"] is False,
         "UNQUALIFIED_LIFECYCLE_ACCEPTANCE")
    return next(p for p in policy["supported_platforms"] if
                (p["opnsense_product_abi"], p["freebsd_pkg_abi"],
                 p["architecture"]) == (product, abi, cpu))


def stage_policy(plugin):
    """Stage byte-identical policy source, never a separate version table."""
    source = ROOT / "compatibility.json"
    need(source.is_file() and not source.is_symlink(), "POLICY_SOURCE_NOT_REGULAR")
    validated_policy()
    destination = plugin / "src" / POLICY_DEST
    need(not destination.exists() and not destination.is_symlink(),
         "POLICY_STAGING_COLLISION")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    need(destination.read_bytes() == source.read_bytes(),
         "POLICY_STAGING_SOURCE_HASH_MISMATCH")
    return hashlib.sha256(source.read_bytes()).hexdigest()


def gate():
    need(os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
         os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_STAGE0_DISPOSABLE_OFFICIAL_MK") == "1",
         "NATIVE_BUILD_NOT_OPTED_IN_TO_ISOLATED_CI")
    # Retain the independently qualified historical KVM isolation witness.
    # The old witness is not a qualification of future FreeBSD 16 guests.
    private.old.guest_gate()
    return qualified_target()


def runtime_providers(catalog, python_suffix):
    resolved = provider.resolve(catalog, "python" + python_suffix)
    idna_name = "py" + python_suffix + "-idna"
    need(idna_name in catalog, "TARGET_PROVIDER_MISSING:domain-policy-idna")
    resolved["domain-policy-idna"] = {"selected": catalog[idna_name]}
    return resolved


def installed_provider_names():
    observed = private.old.qualify_python_provider()
    raw = provider.command("pkg", "rquery", "-r", "OPNsense", "%n|%o|%v")
    catalog = provider.parse_catalog(raw)
    resolved = runtime_providers(catalog, observed["native_plugin_python"])
    provider.installed_python_crosscheck(resolved, observed)
    expected_names = [resolved[role]["selected"]["name"] for role in EXPECTED_ROLES]
    installed = {}
    for role in EXPECTED_ROLES:
        selected = resolved[role]["selected"]
        name = selected["name"]
        record = provider.command("pkg", "query", "%n|%o|%v", name).split("|")
        need(len(record) == 3 and record[0] == name and
             record[1] == selected["origin"] and bool(record[2]),
             "UNQUALIFIED_INSTALLED_TARGET_DEPENDENCY:" + role)
        installed[name] = {"origin": record[1], "version": record[2]}
    need(len(installed) == len(EXPECTED_ROLES),
         "DUPLICATE_OR_MISSING_TARGET_RUNTIME_DEPENDENCY")
    return observed, installed, hashlib.sha256(raw.encode()).hexdigest()


def native_make_variables(plugin, sha, py, installed, platform):
    keys = ("PLUGIN_PKGNAME", "PLUGIN_PKGVERSION", "PLUGIN_ABI", "PLUGIN_HASH",
            "PLUGIN_WWW", "PLUGIN_PYTHON", "PLUGIN_DEPENDS", "PLUGIN_DEVEL")
    result = {key: private.old.mkvar(plugin, sha, key) for key in keys}
    deps = result["PLUGIN_DEPENDS"].split()
    need(result["PLUGIN_PKGNAME"] == NAME and
         result["PLUGIN_PKGVERSION"] == VERSION + "_" + REVISION and
         result["PLUGIN_ABI"] == platform["opnsense_product_abi"] and
         result["PLUGIN_HASH"] == sha and
         result["PLUGIN_WWW"] == PROJECT_URL and
         result["PLUGIN_PYTHON"] == py["native_plugin_python"] and
         result["PLUGIN_DEVEL"] == "" and
         len(deps) == len(installed) and set(deps) == set(installed),
         "NATIVE_MK_VARS_OR_REAL_DEPS_MISMATCH")
    return result


def archived_file(pkg, name):
    names = command(["tar", "-tf", str(pkg)]).decode().splitlines()
    member = private.old.exact_installed_tar_member(names, name)
    return command(["tar", "-xOf", str(pkg), member], timeout=35)


def verify_packaged_domain_policy(pkg):
    """Execute the actual archive's policy/data with the native Python/IDNA."""
    base = "opnsense/scripts/OPNsense/Zapret/backend/"
    with tempfile.TemporaryDirectory(prefix="zapret2-domain-package-") as scratch:
        root = Path(scratch)
        for rel in ("domain_policy.py", "data/public_suffix_list.dat", "data/public_suffix_list.json"):
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archived_file(pkg, base + rel))
        status = json.loads(command([sys.executable, str(root / "domain_policy.py"), "psl-status"]))
        payload = {"discoveries": [
            {"hostname": "video.example.co.uk", "hostlist": "youtube"},
            {"hostname": "a.user.github.io", "hostlist": None},
            {"hostname": "www.faß.de", "hostlist": None}],
            "hostlists": {"youtube": "", "auto": ""}, "automatic": {}, "global_exclude": ""}
        request = root / "request.json"
        request.write_text(json.dumps(payload), encoding="utf-8")
        with request.open("rb") as stream:
            result = subprocess.run([sys.executable, str(root / "domain_policy.py"), "auto-plan"],
                                    stdin=stream, capture_output=True, timeout=30)
        need(result.returncode == 0, "PACKAGED_DOMAIN_POLICY_FAILED")
        plan = json.loads(result.stdout)
        need(plan["additions"] == {"youtube": ["example.co.uk"],
                                   "auto": ["user.github.io", "xn--fa-hia.de"]} and
             plan["unprocessed"] == [] and all(status["rules"].values()),
             "PACKAGED_DOMAIN_PSL_OR_IDNA_MISMATCH")
        return status


def tracked_source_paths():
    """Bind staged source files to the exact tracked checkout, not CI caches."""
    git = ["git", "-c", "safe.directory=" + str(ROOT), "-C", str(ROOT)]
    status = command(git + ["status", "--porcelain", "--untracked-files=no",
                            "--", "src/opnsense", "src/etc"], timeout=25)
    need(not status, "NATIVE_TRACKED_SOURCE_WORKTREE_DIRTY")
    raw = command(git + ["ls-files", "-z", "--", "src/opnsense", "src/etc"],
                  timeout=25)
    need(raw and raw.endswith(b"\0"), "NATIVE_TRACKED_SOURCE_LIST_MISSING")
    entries = raw[:-1].split(b"\0")
    expected = set()
    for entry in entries:
        parts = Path(entry.decode("utf-8")).parts
        need(len(parts) >= 3 and parts[0] == "src" and
             parts[1] in ("opnsense", "etc") and
             "." not in parts and ".." not in parts,
             "NATIVE_TRACKED_SOURCE_PATH_UNQUALIFIED")
        expected.add(Path(*parts[1:]).as_posix())
    need(len(expected) == len(entries), "NATIVE_TRACKED_SOURCE_DUPLICATE")
    return expected


def scrub_staged_source(plugin, expected):
    """Remove only staged Python bytecode; reject any other untracked payload.

    The *checkout* remains untouched. This happens before generated policy and
    private assets are added, so every remaining file must be Git-tracked.
    """
    root = plugin / "src"
    need(root.is_dir() and not root.is_symlink(), "NATIVE_STAGE_SOURCE_ROOT_INVALID")
    actual = set()
    ephemeral = []
    cache_directories = []
    for path in root.rglob("*"):
        need(not path.is_symlink(), "NATIVE_STAGED_SOURCE_SYMLINK")
        if path.is_dir():
            if path.name == "__pycache__":
                cache_directories.append(path)
            continue
        need(path.is_file(), "NATIVE_STAGED_SOURCE_NOT_REGULAR")
        rel = path.relative_to(root).as_posix()
        if rel in expected:
            actual.add(rel)
        elif "__pycache__" in path.relative_to(root).parts and path.suffix == ".pyc":
            ephemeral.append(path)
        else:
            raise Refusal("NATIVE_UNTRACKED_STAGED_SOURCE_FORBIDDEN:" + rel)
    need(actual == expected, "NATIVE_TRACKED_SOURCE_MISSING_OR_DIFFERENT:" +
         repr(sorted(expected - actual)[:4]))
    # Perform validation for the whole inventory before any staged deletion.
    for path in ephemeral:
        path.unlink()
    for directory in sorted(cache_directories, key=lambda p: len(p.parts), reverse=True):
        try:
            directory.rmdir()
        except OSError:
            raise Refusal("NATIVE_UNQUALIFIED_PYCACHE_DIRECTORY:" +
                          directory.relative_to(root).as_posix()) from None
    need(all(path.is_file() and not path.is_symlink()
             for path in (root / rel for rel in expected)),
         "NATIVE_STAGED_TRACKED_FILE_CHANGED_AFTER_CLEANUP")
    return {"tracked_source_files": len(actual),
            "discarded_staged_bytecode_files": len(ephemeral),
            "other_untracked_source_accepted": False,
            "checkout_mutated": False}


def verify_native_package(pkg, plugin, sha, deps, bundle, platform, policy_sha):
    need(pkg.is_file() and not pkg.is_symlink(),
         "NATIVE_PKG_NOT_FOUND")
    try:
        manifest = json.loads(command(["tar", "-xOf", str(pkg), "+MANIFEST"]))
    except (ValueError, UnicodeDecodeError):
        raise Refusal("INVALID_NATIVE_PKG_MANIFEST") from None
    need(manifest.get("name") == NAME and
         manifest.get("version") == VERSION + "_" + REVISION and
         manifest.get("abi") == platform["freebsd_pkg_abi"] and
         manifest.get("arch") == "freebsd:" +
             platform["freebsd_pkg_abi"].split(":")[1] + ":x86:64" and
         manifest.get("origin") == "opnsense/" + NAME and
         manifest.get("www") == PROJECT_URL,
         "NATIVE_PKG_IDENTITY_WRONG")
    need(set(manifest.get("deps", {})) == set(deps),
         "NATIVE_PKG_REAL_DEPENDENCIES_WRONG")
    for name, actual in deps.items():
        entry = manifest["deps"][name]
        need(entry.get("origin") == actual["origin"] and
             entry.get("version") == actual["version"],
             "NATIVE_PKG_DEPENDENCY_PROVIDER_MISMATCH:" + name)
    hooks = manifest.get("scripts", {})
    need(isinstance(hooks, dict) and set(hooks) == set(HOOKS.values()),
         "NATIVE_PKG_FOUR_HOOK_PHASES_CHANGED")
    for filename, phase in HOOKS.items():
        src = (plugin / filename).read_bytes()
        need(src.endswith(b"\n") and not src.endswith(b"\n\n"),
             "NATIVE_HOOK_SOURCE_ENDING_UNQUALIFIED")
        expected = src.replace(b"%", b"%25")[:-1]
        need(isinstance(hooks[phase], str) and hooks[phase].encode() == expected,
             "NATIVE_MANUAL_HOOK_BYTES_CHANGED:" + phase)
    files = manifest.get("files")
    need(isinstance(files, dict) and len(files) >= 291,
         "NATIVE_SOURCE_FILESET_INCOMPLETE")
    source = plugin / "src"
    name_to_source = {}
    for path in source.rglob("*"):
        need(not path.is_symlink(), "SOURCE_SYMLINK_NOT_QUALIFIED")
        if not path.is_file():
            continue
        rel = path.relative_to(source).as_posix()
        need("/usr/local/" + rel in files, "NATIVE_SOURCE_MISSING:" + rel)
        name_to_source[rel] = path
    need(len(name_to_source) == len(files) - 1,
         "NATIVE_UNEXPECTED_STAGED_FILE_COUNT")  # one generated version marker
    source_policy = (ROOT / "compatibility.json").read_bytes()
    staged_policy = (source / POLICY_DEST).read_bytes()
    need(staged_policy == source_policy and
         hashlib.sha256(staged_policy).hexdigest() == policy_sha,
         "POLICY_STAGED_SOURCE_MISMATCH")
    need("/usr/local/" + POLICY_DEST in files, "POLICY_MISSING_FROM_MANIFEST")
    names = command(["tar", "-tf", str(pkg)]).decode().splitlines()
    archived_policy = archived_file(pkg, POLICY_DEST)
    need(archived_policy == source_policy and
         hashlib.sha256(archived_policy).hexdigest() == policy_sha,
         "POLICY_ARCHIVED_BYTES_MISMATCH")
    modes = command(["tar", "-tvf", str(pkg)]).decode().splitlines()
    for rel, path in name_to_source.items():
        key = "usr/local/" + rel
        candidates = [name for name in names if name.lstrip("./") == key]
        need(len(candidates) == 1,
             "NATIVE_ARCHIVE_MISSING_SOURCE_MEMBER:" + rel +
             ":count=" + str(len(candidates)) +
             ":near=" + ",".join(name for name in names
                                 if Path(name).name == Path(rel).name)[:250])
        member = private.old.exact_installed_tar_member(names, rel)
        got = command(["tar", "-xOf", str(pkg), member], timeout=35)
        need(got == path.read_bytes(), "NATIVE_ARCHIVE_SOURCE_BYTES_CHANGED:" + rel)
    need(archived_file(pkg, PURGE_SCRIPT) ==
         (ROOT / "scripts/purge-os-zapret2-restyle.sh").read_bytes(),
         "NATIVE_STAGED_PERSISTENT_PURGE_DIFFERS_FROM_G01_CANONICAL")
    for rel in (SERVICE, PURGE_SCRIPT, BINARY, LAUNCHER,
                "libexec/zapret2-restyle/check-curl-impersonate.sh"):
        member = private.old.exact_installed_tar_member(names, rel)
        listed = [line.split()[0] for line in modes
                  if line.rstrip().endswith(" " + member)]
        need(listed == ["-rwxr-xr-x"],
             "NATIVE_ARCHIVED_SERVICE_OR_PRIVATE_NOT_0755:" + rel)
    need(hashlib.sha256(archived_file(pkg, BINARY)).hexdigest() ==
         bundle["private_binary_sha256"],
         "NATIVE_ARCHIVE_PRIVATE_ELF_SHA_CHANGED")
    # Official Mk annotation/version marker generated from exact project hash.
    annotation = manifest.get("annotations", {})
    marker = archived_file(pkg, "opnsense/version/zapret2-restyle")
    need(sha.encode() in marker and len(marker) >= 40,
         "NATIVE_PROJECT_HASH_ANNOTATION_MISSING")
    domain_policy = verify_packaged_domain_policy(pkg)
    return {"name": manifest["name"], "version": manifest["version"],
            "actual_file_count": len(files),
            "actual_dependencies": manifest["deps"],
            "original_manual_hooks": list(HOOKS.values()),
            "source_service_mode": "0755", "private_executables_mode": "0755",
            "source_package_hash_annotation": True,
            "sha256": hashlib.sha256(pkg.read_bytes()).hexdigest(),
            "compatibility_sha256": policy_sha,
            "compatibility_archive_equals_source": True,
            "compatibility_qualified_abi": platform["freebsd_pkg_abi"],
            "packaged_domain_policy": domain_policy}


def verified_private_source(lock, bundle, platform):
    """Fail closed before packaging, preserving target ELF/ldd/smoke gates."""
    need(lock["abi"] == platform["freebsd_pkg_abi"],
         "PRIVATE_CURL_PIN_TARGET_ABI_MISMATCH")
    if lock["selection"] == "exploratory":
        need(os.environ.get("ZAPRET2_NATIVE_RELEASE_CANDIDATE") != "1",
             "PRIVATE_CURL_RELEASE_REQUIRES_EXACT_PIN")
        return False
    fields = (("version", "latest_version_diagnostic", "VERSION"),
              ("source_pkg_sha256", "signed_freebsd_latest_package_sha256",
               "SOURCE_PACKAGE_SHA256"),
              ("elf_sha256", "private_binary_sha256", "ELF_SHA256"),
              ("chrome_profile", "profile", "CHROME_PROFILE"))
    for wanted, observed, label in fields:
        if bundle[observed] != lock[wanted]:
            # The signed-source bundle has already passed native validation,
            # ldd and smoke checks. Report only bounded public identities;
            # observation is not approval and MUST NOT permit packaging.
            evidence = {
                "version": bundle["latest_version_diagnostic"],
                "source_pkg_sha256": bundle["signed_freebsd_latest_package_sha256"],
                "elf_sha256": bundle["private_binary_sha256"],
                "chrome_profile": bundle["profile"],
            }
            patterns = {
                "version": r"[0-9A-Za-z][0-9A-Za-z._,+~$-]{0,127}",
                "source_pkg_sha256": r"[a-f0-9]{64}",
                "elf_sha256": r"[a-f0-9]{64}",
                "chrome_profile": r"chrome[0-9]{1,8}",
            }
            reason = "PRIVATE_CURL_PIN_" + label + "_MISMATCH"
            if all(isinstance(evidence[key], str) and
                   re.fullmatch(pattern, evidence[key])
                   for key, pattern in patterns.items()):
                reason += ":UNQUALIFIED_SIGNED_SOURCE=" + json.dumps(
                    evidence, sort_keys=True, separators=(",", ":"))
            raise Refusal(reason)
    return True


def build():
    gate()
    sha = git_head()
    py, installed, catalog_digest = installed_provider_names()
    with tempfile.TemporaryDirectory(prefix="zapret2-native-build-") as scratch:
        official = private.old.clone_official(Path(scratch))
        plugin = private.old.prepare_source(official)
        staged_source = scrub_staged_source(plugin, tracked_source_paths())
        platform = qualified_target(py)
        policy_sha = stage_policy(plugin)
        variables = native_make_variables(plugin, sha, py, installed, platform)
        lock = validated_policy()["private_curl_impersonate"]
        previous_version = os.environ.get("ZAPRET2_CURL_PIN_VERSION")
        if lock["selection"] == "pinned":
            os.environ["ZAPRET2_CURL_PIN_VERSION"] = lock["version"]
        else:
            os.environ.pop("ZAPRET2_CURL_PIN_VERSION", None)
        try:
            if (os.environ.get("ZAPRET2_CURL_CI_CACHE") == "1" and
                    lock["selection"] == "pinned"):
                private_dir, bundle = private.prepare_private(
                    plugin, Path(scratch), cache_pin=lock["source_pkg_sha256"])
            else:
                private_dir, bundle = private.prepare_private(plugin, Path(scratch))
        finally:
            if previous_version is None:
                os.environ.pop("ZAPRET2_CURL_PIN_VERSION", None)
            else:
                os.environ["ZAPRET2_CURL_PIN_VERSION"] = previous_version
        private_pin_verified = verified_private_source(lock, bundle, platform)
        # Observable discovery only, not approval for a floating release.
        print("NATIVE_CURL_SOURCE_EVIDENCE=" + json.dumps({
            "selection": lock["selection"],
            "version": bundle["latest_version_diagnostic"],
            "source_pkg_sha256": bundle["signed_freebsd_latest_package_sha256"],
            "elf_sha256": bundle["private_binary_sha256"],
            "chrome_profile": bundle["profile"],
            "abi": lock["abi"],
            "verified_release_pin": private_pin_verified
        }, sort_keys=True), flush=True)
        command(["make", "-C", str(plugin), "PLUGIN_HASH=" + sha,
                 "PLUGIN_WWW=" + PROJECT_URL, "package"], timeout=370)
        pkg = plugin / "work" / "pkg" / (NAME + "-" + VERSION + "_" + REVISION + ".pkg")
        evidence = verify_native_package(pkg, plugin, sha, installed, bundle,
                                         platform, policy_sha)
        # Preserve the existing CLI delivery: one package in dist/, no
        # published repo/release and never install this candidate.
        output = ROOT / "dist"
        need(not output.is_symlink(), "DIST_IS_UNTRUSTED_SYMLINK")
        if output.exists():
            need(output.is_dir(), "DIST_IS_NOT_DIRECTORY")
            shutil.rmtree(output)
        output.mkdir()
        dest = output / pkg.name
        shutil.copyfile(pkg, dest)
        need(hashlib.sha256(dest.read_bytes()).hexdigest() == evidence["sha256"],
             "DIST_PACKAGE_SHA_CHANGED")
    return {"schema": 1, "status": "PASS_OFFICIAL_NATIVE_BUILD_SOURCE_ONLY",
            "project_sha": sha, "framework_sha": private.old.UPSTREAM_SHA,
            "target_abi": platform["freebsd_pkg_abi"], "provider_catalog_sha256": catalog_digest,
            "evaluated_native_make": variables,
            "private_signed_source_sha256": bundle["signed_freebsd_latest_package_sha256"],
            "private_elf_sha256": bundle["private_binary_sha256"],
            "private_chrome_profile": bundle["profile"],
            "private_target_libraries": bundle["target_ldd_libraries"],
            "private_release_source_lock_verified": private_pin_verified,
            "private_source_version": bundle["latest_version_diagnostic"],
            "real_native_pkg": evidence,
            "tracked_stage_source": staged_source,
            "output": "dist/" + NAME + "-" + VERSION + "_" + REVISION + ".pkg",
            "production_script_uses_official_Mk": True,
            "actual_product_pkg_installed": False,
            "publication_approved": False, "owner_appliance_modified": False,
            "stage0_closed": False, "stage1_admitted": False}


def main():
    try:
        report = build()
        # Copyback consumers compare actual provider/manifest identities rather
        # than keeping a second hardcoded dependency count in workflow YAML.
        (ROOT / "dist/native-build-evidence.json").write_text(
            json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    except (Refusal, private.old.Refusal, provider.Refusal,
            ValueError, TypeError, OSError, KeyError) as exc:
        print("NATIVE_OPNSENSE_PACKAGE=REFUSED:" + str(exc), file=sys.stderr)
        return 2
    print("NATIVE_OPNSENSE_PACKAGE=" + json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
