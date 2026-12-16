#!/usr/bin/env python3
"""S13 C4-B1 real installed FreeBSD cold STOPPED boot-hook acceptance.

First boot captures *real installed* STOPPED service semantic evidence and
the original shared Apply journal under original FD9, writing exactly the
existing Lab durable snapshot for a controlled job. The guest powers down
and reboots with the persisted qcow2. The REAL 20-zapret boot syshook must
then consume the proven STOPPED obligation without starting ordinary Zapret2.

The snapshot is a deliberately controlled Lab input, not a crash of an
actual HTTP Strategy Lab worker. Not sudden power-loss evidence.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from s13_c4_config_path_diagnostic import (inventory as model_path_inventory,
    changes as model_path_changes, version_metadata_only_footprint,
    root_version_matches_declared_schema, config_scope_inventory,
    config_scope_changes, InventoryRefused, zapret_root_attribute_index,
    root_attribute_changes, sorted_metadata_only_footprint,
    bounded_boot_metadata_digest)
from s13_c4_runtime_config_diagnostic import (
    inventory as rendered_inventory, changed as rendered_changes,
    controlled_fixture_predicates)

HERE = Path(__file__).resolve().parent
SHA = os.environ.get("ZAPRET2_NATIVE_PROJECT_SHA", "")
ENV = ("GITHUB_ACTIONS", "ZAPRET2_NATIVE_BUILD_CI",
       "ZAPRET2_S13_C4_COLD_STOPPED_VM")
REQUIRED = {"GITHUB_ACTIONS": "true", "ZAPRET2_NATIVE_BUILD_CI": "1",
            "ZAPRET2_S13_C4_COLD_STOPPED_VM": "1"}
SERVICE = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh")
BACKEND = SERVICE.parent / "backend"
BOOT = Path("/usr/local/etc/rc.syshook.d/start/20-zapret")
ROOT = Path("/var/db/zapret2-restyle")
WITNESS = ROOT / "s13-c4-cold-boot-witness.json"
JOURNAL = Path("/var/db/zapret2/shared-apply/operation.json")
ENGINE = Path("/usr/local/etc/zapret2/binaries/my/dvtws2")
RENDERED = Path("/usr/local/etc/zapret2/zapret.conf")
PID = Path("/var/run/dvtws2.pid")

if not sys.platform.startswith("freebsd"):
    print("S13_C4_REBOOT_REFUSED=DISPOSABLE_FREEBSD_ONLY", flush=True)
    sys.exit(2)

# A disposable clean-install VM has no installed backend until --seed
# completes the genuine package setup. All evidence/cold-boot commands must
# import the exact installed backend, never a checkout substitute.
if sys.argv[1:] not in (["--seed"], ["--seed-running"]):
    sys.path.insert(0, str(BACKEND))
    import strategy_lab_durable as durable
    from voice_ipfw_adapter import require_lifecycle_lock


def need(condition, message):
    if not condition:
        raise RuntimeError("S13_C4_REBOOT_REFUSED=" + message)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def preflight():
    need(os.geteuid() == 0 and
         all(os.environ.get(k) == v for k, v in REQUIRED.items()) and
         re.fullmatch(r"[0-9a-f]{40}", SHA) is not None,
         "ROOT_DISPOSABLE_PIN_REQUIRED")
    require_lifecycle_lock()
    source = HERE.parent / "src/opnsense/scripts/OPNsense/Zapret"
    need(SERVICE.is_file() and not SERVICE.is_symlink() and
         sha(SERVICE) == sha(source / "zapret_service.sh") and
         ENGINE.is_file() and not ENGINE.is_symlink(), "INSTALLED_SOURCE_DRIFT")
    need(BOOT.is_file() and not BOOT.is_symlink() and
         sha(BOOT) == sha(HERE.parent / "src/etc/rc.syshook.d/start/20-zapret"),
         "INSTALLED_BOOT_HOOK_DRIFT")
    need(JOURNAL.is_file() and not JOURNAL.is_symlink(), "MISSING_ORIGINAL_WAL")
    need(ROOT.is_dir() and not ROOT.is_symlink(), "PERSISTENT_STORAGE_MISSING")


def evidence():
    env = dict(os.environ)
    env["STRATEGY_LAB_LIFECYCLE_OWNER"] = "1"
    result = subprocess.run([str(SERVICE), "strategy-lab-evidence"], env=env,
                            pass_fds=(9,), capture_output=True, timeout=60,
                            check=False)
    need(result.returncode == 0 and not result.stderr and 0 < len(result.stdout) < 65536,
         "ORIGINAL_SEMANTIC_EVIDENCE_FAILED")
    proof = json.loads(result.stdout)
    durable._valid_snapshot(proof)
    need(proof["source"] == "zapret_service", "WRONG_SEMANTIC_OWNER")
    return proof


def fsync_dir(path: Path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_witness(payload: dict):
    need(not WITNESS.exists() and not WITNESS.is_symlink(), "FOREIGN_WITNESS")
    with WITNESS.open("xb") as output:
        os.fchmod(output.fileno(), 0o600)
        output.write(durable._bytes(payload))
        output.flush()
        os.fsync(output.fileno())
    fsync_dir(ROOT)


def config_semantic_fingerprints(raw: bytes) -> dict:
    """Conservative, fixture-only native Config fingerprints.

    Match the existing native stopped-upgrade contract: strip exactly one
    OPNsense root <revision> node and serialization whitespace, preserving
    every other Config subtree/value. Report digest equality only.
    """
    import copy
    import xml.etree.ElementTree as ET
    root = ET.fromstring(raw)
    need(root.tag == "opnsense" and len(root.findall("revision")) <= 1,
         "CONFIG_CANONICALIZATION_UNQUALIFIED")
    zapret = root.findall("./OPNsense/Zapret")
    need(len(zapret) == 1, "CONFIG_ZAPRET_SCOPE_NOT_UNIQUE")
    model = copy.deepcopy(zapret[0])
    copy_root = copy.deepcopy(root)
    for revision in copy_root.findall("revision"):
        copy_root.remove(revision)

    def strip_whitespace(node):
        if not (node.text or "").strip():
            node.text = None
        node.tail = None
        for child in node:
            strip_whitespace(child)

    strip_whitespace(copy_root)
    strip_whitespace(model)
    return {
        "revisionless_config_sha256":
            hashlib.sha256(ET.tostring(copy_root, encoding="utf-8")).hexdigest(),
        "zapret_model_sha256":
            hashlib.sha256(ET.tostring(model, encoding="utf-8")).hexdigest(),
    }


def install_passive_boot_observers():
    """Test-only hooks bracketing original 20-zapret, no service actions.

    Both observers only write one fixed marker to plugin-owned persistent
    storage. They cannot complete a Lab receipt, inspect Config or open FD9.
    They distinguish a missing startup syshook invocation from a failed 20.
    """
    for slot, label in ((19, "before"), (21, "after")):
        path = Path(f"/usr/local/etc/rc.syshook.d/start/{slot}-zapret-c4-disposable-observer")
        marker = ROOT / f"s13-c4-boot-{label}.done"
        rendered_hash = ROOT / f"s13-c4-boot-{label}.rendered-sha256"
        need(not path.exists() and not path.is_symlink() and
             not marker.exists() and not marker.is_symlink() and
             not rendered_hash.exists() and not rendered_hash.is_symlink(),
             "FOREIGN_PASSIVE_BOOT_OBSERVER")
        contents = (
            "#!/bin/sh\n"
            "# Disposable CI-only witness. No Start, Stop, Config or IPFW.\n"
            "umask 077\n"
            f"if [ -f '{RENDERED}' ] && [ ! -L '{RENDERED}' ]; then\n"
            f"    /sbin/sha256 -q '{RENDERED}' > '{rendered_hash}' 2>/dev/null || :\n"
            "fi\n"
            f"printf '{label}\n' > '{marker}'\n"
            "exit 0\n"
        ).encode("ascii")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600)
        try:
            os.fchmod(fd, 0o755)
            with os.fdopen(fd, "wb", closefd=False) as output:
                output.write(contents)
                output.flush()
                os.fsync(output.fileno())
        finally:
            os.close(fd)
        fsync_dir(path.parent)
        need(path.is_file() and not path.is_symlink() and
             stat.S_IMODE(path.stat().st_mode) == 0o755 and
             path.read_bytes() == contents, "PASSIVE_BOOT_INSTALL_NOT_ATTESTED")


def passive_boot_diagnostics(initial: dict):
    for label in ("before", "after"):
        marker = ROOT / f"s13-c4-boot-{label}.done"
        present = (marker.is_file() and not marker.is_symlink() and
                   marker.stat().st_uid == 0 and marker.stat().st_nlink == 1 and
                   marker.read_bytes() == (label + "\n").encode("ascii"))
        print(f"S13_C4_REBOOT_PASSIVE_{label.upper()}=" +
              ("PRESENT" if present else "ABSENT"), flush=True)
    # This observer runs only on a failed boot receipt, under original FD9.
    # It is *read-only*: never treat its successful result as a restoration,
    # never call the physical actuator and never create a missing receipt.
    try:
        current = durable.native_cold_stopped_evidence()
        durable._valid_snapshot(current)
        # Disclosure-safe semantic predicates: booleans only. Never expose
        # hashes, Config contents, release identifiers, native argv or WAL.
        predicates = {name: initial.get(name) == current.get(name)
                      for name in ("state", "child_running", "supervisor_running",
                                   "runtime_args_hash", "effective_config_hash",
                                   "normal_firewall_hash", "bound_auto")}
        print("S13_C4_REBOOT_READONLY_PREDICATES=" +
              json.dumps(predicates, sort_keys=True, separators=(",", ":")),
              flush=True)
        print("S13_C4_REBOOT_READONLY_ELIGIBILITY=" +
              ("SEMANTIC_MATCH" if durable._same_semantics(initial, current)
               else "SEMANTIC_DRIFT"), flush=True)
    except RuntimeError as error:
        reason = str(error)
        if not re.fullmatch(r"[a-z][a-z0-9-]{2,64}", reason):
            reason = "unclassified"
        print("S13_C4_REBOOT_READONLY_REFUSAL=" + reason, flush=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        print("S13_C4_REBOOT_READONLY_REFUSAL=unclassified-observer", flush=True)


def installed_model_schema() -> bytes:
    """Attest the *installed* OPNsense MVC schema against exact checkout."""
    name = "src/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml"
    source = HERE.parent / name
    installed = Path("/usr/local/opnsense/mvc/app/models/OPNsense/Zapret/Zapret.xml")
    need(installed.is_file() and not installed.is_symlink() and
         source.is_file() and sha(installed) == sha(source),
         "INSTALLED_ZAPRET_MODEL_SCHEMA_DRIFT")
    return installed.read_bytes()


def seed_real_stopped(*, running=False):
    """Installed original Apply then clean Stop; do not inject a P1 event.

    The independent C3 native-P1 stimulus is already accepted separately.
    This C4 preimage must not depend on its deliberately hostile checkpoint.
    """
    need(os.geteuid() == 0 and
         all(os.environ.get(k) == v for k, v in REQUIRED.items()) and
         re.fullmatch(r"[0-9a-f]{40}", SHA) is not None,
         "REAL_STOPPED_SEED_DISPOSABLE_ONLY")
    import importlib.util
    import xml.etree.ElementTree as ET
    def load(filename):
        spec = importlib.util.spec_from_file_location(
            "s13_c4_" + filename.replace("-", "_").replace(".", "_"), HERE / filename)
        need(spec is not None and spec.loader is not None,
             "REAL_STOPPED_SOURCE_UNAVAILABLE")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    canary = load("stage2-opnsense-schema3-native-lifecycle.py")
    canary.native_root()
    g04 = load("stage2-opnsense-g04-native-config.py")
    g04.verify_native_pkg_and_first_config()
    need(not ENGINE.exists() and not JOURNAL.exists() and not PID.exists(),
         "REAL_STOPPED_NOT_CLEAN_INSTALL")
    runtime = load("stage2-opnsense-g04-native-runtime.py")
    cache = load("stage5-native-protected-update.py")
    cache.seed_qualified_stable_tag_for_disposable_guest(
        load("stage2-opnsense-g03-first-install.py"), schema3_canary=True)
    original_config = Path("/conf/config.xml").read_bytes()
    installed_digest = runtime.setup_upstream()
    need(ENGINE.is_file() and not ENGINE.is_symlink() and
         sha(ENGINE) == installed_digest and
         Path("/conf/config.xml").read_bytes() == original_config and
         not JOURNAL.exists() and not PID.exists(),
         "REAL_STOPPED_UPSTREAM_INSTALL_DRIFT")
    default = ET.fromstring(original_config).find("./OPNsense/Zapret")
    need(default is not None and default.findtext("general/enabled") == "0" and
         (default.findtext("general/waninterface") or "") == "" and
         default.findtext("hostlist/mode") == "list",
         "REAL_STOPPED_DEFAULT_STRATEGY_NOT_ATTESTED")
    baseline_code = (
        "require_once('script/load_phalcon.php');"
        "$m=new \\OPNsense\\Zapret\\Zapret();"
        "$n=$m->getNodes();"
        "echo json_encode($n['hostlist']['telegramips']??null, JSON_THROW_ON_ERROR);"
    )
    baseline = subprocess.run(["/usr/local/bin/php", "-r", baseline_code],
                              capture_output=True, text=True, timeout=30, check=False)
    need(baseline.returncode == 0 and not baseline.stderr,
         "REAL_STOPPED_PHP_BASELINE_REFUSED")
    saved = json.loads(baseline.stdout)
    need(type(saved) is str, "REAL_STOPPED_BASELINE_INVALID")
    request = canary.envelope(
        {"general": {"waninterface": "lo0", "enabled": "1"},
         "hostlist": {"mode": "auto"}}, saved)
    applied = subprocess.run([str(SERVICE), "shared-apply-run", "strategies", request],
                             env=canary.owner_service_environment(),
                             capture_output=True, text=True, timeout=420, check=False)
    need(applied.returncode == 0 and
         re.search(r"(?m)^applied-id=[0-9a-f]{32}$", applied.stdout),
         "REAL_STOPPED_NATIVE_APPLY_REFUSED")
    generation = canary.committed_id()
    child = canary.check_process(True)
    learning, debug_inode = canary.schema3_receipts(generation, child)
    if running:
        need(canary.committed_id() == generation and PID.is_file(),
             "REAL_RUNNING_ORIGINAL_OWNER_REQUIRED")
        print("S13_C4_RUNNING_SEED=PASS_ORIGINAL_BOUND_AUTO", flush=True)
        return
    config_image = Path("/conf/config.xml").read_bytes()
    stop = subprocess.run([str(SERVICE), "stop", "--configd-receipt"],
                          env=canary.owner_service_environment(),
                          capture_output=True, text=True, timeout=180, check=False)
    need(stop.returncode == 0 and stop.stdout.splitlines()[-2:] == [
         "zapret-api-lifecycle-before-v1:stop:RUNNING",
         "zapret-api-lifecycle-v1:stop:stopped"] and
         "native-common-stop-continuation=qualified" in stop.stdout.splitlines(),
         "REAL_STOPPED_ORIGINAL_FD9_STOP_REFUSED")
    canary.check_process(False)
    canary.stopped_receipts(generation, learning, debug_inode)
    need(canary.committed_id() == generation and
         Path("/conf/config.xml").read_bytes() == config_image and
         not runtime.owned_rules(), "REAL_STOPPED_OWNER_OR_IPFW_DRIFT")
    print("S13_C4_REBOOT_REAL_STOPPED_PREP=PASS_ORIGINAL_FD9_CLEAN_NO_P1_INJECTION",
          flush=True)


def sealed_common_template_probe():
    """Inspect only the existing sealed private Common Apply template.

    No global Config writer and no new engine; private digest never logged.
    """
    from shared_apply_operation import SharedApplyOperation, committed_owner, committed_manifest
    from shared_apply_seal import WORK
    require_lifecycle_lock()
    operation = SharedApplyOperation(owner=0).read()
    need(type(operation) is dict and operation.get("phase") == "committed" and
         not {"found", "failure", "stop_force", "stop_cleanup"} & operation.keys(),
         "SEALED_COMMON_OWNER_MISSING")
    owner = committed_owner(operation)
    pin = committed_manifest(operation)
    need(type(owner) is dict and owner.get("page") == "strategies" and
         type(owner.get("id")) is str and
         re.fullmatch(r"[0-9a-f]{32}", owner["id"]) is not None and
         type(pin) is dict, "SEALED_COMMON_OWNER_UNQUALIFIED")
    folder = WORK / owner["id"] / "templates"
    path = folder / "usr/local/etc/zapret2/zapret.conf"
    if not path.exists() and not path.is_symlink():
        return {"owner_id": owner["id"], "digest": None, "fixture": None}
    info = path.lstat()
    need(path.is_file() and not path.is_symlink() and
         info.st_uid == 0 and info.st_nlink == 1 and
         not (stat.S_IMODE(info.st_mode) & 0o022) and
         0 < info.st_size <= 1048576 and
         folder.is_dir() and not folder.is_symlink(),
         "SEALED_COMMON_TEMPLATE_UNQUALIFIED")
    data = path.read_bytes()
    need(path.lstat().st_ino == info.st_ino and
         path.lstat().st_mtime_ns == info.st_mtime_ns and
         len(data) == info.st_size, "SEALED_COMMON_TEMPLATE_DRIFT")
    return {"owner_id": owner["id"],
            "digest": hashlib.sha256(data).hexdigest(),
            "fixture": controlled_fixture_predicates(data)}


def canonicalize_clean_stopped_fixture(initial: dict) -> dict:
    """One original-FD9, test-only preimage qualification, before Lab capture.

    The previous test deliberately captured a stale global rendered config
    left by a successful Common Apply+Stop. The genuine boot regenerated the
    *same* sealed immutable Common template, so the stale snapshot could not
    truthfully satisfy the strict product Stage90 semantic comparison.

    Exercise only the existing OPNsense template reload used by the original
    service, with zero ordinary physical Start/Stop/Config save/IPFW mutation.
    No recovery receipt can be written here. Require all original owner/WAL,
    saved Config and process/IPFW invariants before accepting the fixture.
    """
    need(initial["source"] == "zapret_service" and
         initial["state"] == "STOPPED" and
         initial["child_running"] is False and
         initial["supervisor_running"] is False and
         initial["normal_firewall_hash"] == "empty" and
         not PID.exists() and not PID.is_symlink(),
         "CANONICAL_SEED_NOT_VERIFIED_STOPPED")
    require_lifecycle_lock()
    before_config_xml = sha(Path("/conf/config.xml"))
    before_common_wal = sha(JOURNAL)
    template = sealed_common_template_probe()
    need(template["digest"] is not None and
         template["fixture"] == {"ZAPRET_ENABLED": True,
                                 "WAN_IF": True, "HOSTLIST_MODE": True},
         "CANONICAL_SEED_NOT_ORIGINAL_SEALED_TEMPLATE")
    before_foreign = subprocess.run(["/sbin/ipfw", "-q", "list"],
                                    capture_output=True, timeout=30, check=False)
    old_rendered = sha(RENDERED)
    was_stale = old_rendered != template["digest"]
    if was_stale:
        result = subprocess.run(["/usr/local/sbin/configctl", "template", "reload",
                                 "OPNsense/Zapret"], capture_output=True,
                                timeout=120, check=False)
        need(result.returncode == 0,
             "CANONICAL_SEED_ORIGINAL_TEMPLATE_RELOAD_REFUSED")
    observed = evidence()
    after_foreign = subprocess.run(["/sbin/ipfw", "-q", "list"],
                                   capture_output=True, timeout=30, check=False)
    after_template = sealed_common_template_probe()
    need(after_template == template and
         observed["effective_config_hash"] == template["digest"] and
         sha(RENDERED) == template["digest"],
         "CANONICAL_SEED_RENDERED_NOT_SEALED_TEMPLATE")
    need({key: value for key, value in initial.items()
          if key != "effective_config_hash"} ==
         {key: value for key, value in observed.items()
          if key != "effective_config_hash"} and
         sha(Path("/conf/config.xml")) == before_config_xml and
         sha(JOURNAL) == before_common_wal and
         before_foreign.returncode == after_foreign.returncode and
         before_foreign.stdout == after_foreign.stdout and
         before_foreign.stderr == after_foreign.stderr and
         not PID.exists() and not PID.is_symlink(),
         "CANONICAL_SEED_MODIFIED_ORIGINAL_STATE")
    print("S13_C4_REBOOT_CANONICAL_STOPPED_PREIMAGE=" +
          ("PASS_STALE_RENDERED_REPAIRED" if was_stale else
           "PASS_ALREADY_ORIGINAL_SEALED_TEMPLATE"), flush=True)
    return observed


def capture_product_stage10(job: str, store, initial: dict) -> dict:
    """Real installed Stage10 function, controlled GUI projection only.

    No test-only template reload, pre-repair or direct DurableStore.capture.
    The genuine PHP/FD3/FD4 path must publish the snapshot itself.
    """
    from auto_detect_destination_commit import _target, _target_identity
    source = HERE.parent / 'src/opnsense/scripts/OPNsense/Zapret'
    for index, relative in enumerate(('strategy_lab/lifecycle.sh', 'backend/strategy_lab_durable.py',
                                      'backend/shared_apply_render.py', 'shared_apply_config.php'), 1):
        installed, checkout = SERVICE.parent / relative, source / relative
        need(installed.is_file() and checkout.is_file() and not installed.is_symlink() and
             not checkout.is_symlink(), 'STAGE10_SOURCE_MISSING_' + str(index))
        need(sha(installed) == sha(checkout), 'STAGE10_SOURCE_DRIFT_' + str(index))
    print('S13_C4_STAGE10_CHECKPOINT=SOURCE_ATTESTED', flush=True)
    require_lifecycle_lock()
    durable._valid_snapshot(initial)
    need(initial['state'] == 'STOPPED' and not store.pending(), 'STAGE10_ORIGINAL_STOPPED_REQUIRED')
    template = sealed_common_template_probe()
    need(template['digest'] is not None and sha(RENDERED) != template['digest'],
         'STAGE10_FIXTURE_MUST_BE_GENUINELY_STALE')
    config = Path('/conf/config.xml')
    saved, wal = sha(config), sha(JOURNAL)

    def list_images():
        images = []
        for name in ('hostlist.txt', 'hostlist-exclude.txt'):
            path = RENDERED.parent / name
            try:
                path.lstat()
            except FileNotFoundError:
                images.append(None)
                continue
            data, info = _target(path, 0)
            images.append((data, _target_identity(info)))
        return tuple(images)

    lists = list_images()
    before_inode = RENDERED.lstat().st_ino
    foreign = subprocess.run(['/sbin/ipfw', '-q', 'list'], capture_output=True, timeout=30, check=False)
    need(foreign.returncode == 0 and not foreign.stderr, 'STAGE10_IPFW_PREIMAGE_REQUIRED')
    print('S13_C4_STAGE10_CHECKPOINT=PREIMAGE_ATTESTED', flush=True)
    # The locked child is not a public alternate route. No actual FD4 => no
    # publication, no durable obligation and no change to the original files.
    refused = subprocess.run(['/usr/local/bin/python3', str(BACKEND / 'strategy_lab_durable.py'),
        'capture-bound-stopped-locked', 'automated', job, template['owner_id'], saved, wal],
        pass_fds=(9,), capture_output=True, timeout=30, check=False)
    need(refused.returncode == 69 and not refused.stdout and not store.pending() and
         sha(RENDERED) == initial['effective_config_hash'] and list_images() == lists and
         sha(config) == saved and sha(JOURNAL) == wal, 'STAGE10_UNHELD_FD4_MUTATED')
    print('S13_C4_STAGE10_CHECKPOINT=MISSING_FD4_REFUSED', flush=True)
    script = r'''
set -eu
SCRIPT_DIR=/usr/local/opnsense/scripts/OPNsense/Zapret
STRATEGY_LAB_JQ=/usr/local/bin/jq
STRATEGY_LAB_DURABLE_OWNER=1
STRATEGY_LAB_LIFECYCLE_OWNER=1
JOB_ID="$1"
JOB_DIR="$2"
export STRATEGY_LAB_DURABLE_OWNER STRATEGY_LAB_LIFECYCLE_OWNER JOB_ID JOB_DIR
strategy_lab_status_file(){ printf '%s/status.json\n' "$JOB_DIR"; }
# Only the disposable GUI projection is substituted. All capture, native
# evidence, Config/P2a lock, and persistent store code is the installed code.
strategy_lab_set_json_field(){
    [ "$1" = "$JOB_ID" ] && [ "$2" = lifecycle_snapshot ] || return 1
    cp "$3" "$JOB_DIR/status-projection.json"
}
. "$SCRIPT_DIR/strategy_lab/lifecycle.sh"
strategy_lab_capture_initial_service_state
[ "$STRATEGY_LAB_INITIAL_SERVICE_STATE" = STOPPED ]
[ "$STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE" = zapret_service ]
'''
    with tempfile.TemporaryDirectory(prefix='s13-c4-stage10-', dir='/var/tmp') as directory:
        # The real capture may have a durable obligation if a receipt is lost.
        # Do not impose a kill timeout on the joined native mutation chain.
        print('S13_C4_STAGE10_CHECKPOINT=PRODUCT_INVOKED', flush=True)
        result = subprocess.run(['/bin/sh', '-c', script, 'stage10', job, directory],
                                pass_fds=(9,), capture_output=True, check=False)
        if result.returncode != 0:
            print('S13_C4_STAGE10_CHILD_RC=' + str(result.returncode), flush=True)
        need(result.returncode == 0, 'STAGE10_PRODUCT_CAPTURE_REFUSED')
        print('S13_C4_STAGE10_CHECKPOINT=PRODUCT_RETURNED', flush=True)
        projection = Path(directory) / 'lifecycle-snapshot.json'
        gui = Path(directory) / 'status-projection.json'
        need(projection.is_file() and gui.is_file(), 'STAGE10_PROJECTION_MISSING')
        raw = projection.read_bytes()
        need(raw == gui.read_bytes() ==
             store.read_pending('automated', job), 'STAGE10_DURABLE_PROJECTION_DRIFT')
    print('S13_C4_STAGE10_CHECKPOINT=PROJECTION_ATTESTED', flush=True)
    observed = evidence()
    after_foreign = subprocess.run(['/sbin/ipfw', '-q', 'list'], capture_output=True, timeout=30, check=False)
    need({k: v for k, v in observed.items() if k != 'effective_config_hash'} ==
         {k: v for k, v in initial.items() if k != 'effective_config_hash'} and
         observed['effective_config_hash'] == template['digest'] == sha(RENDERED) and
         RENDERED.lstat().st_ino != before_inode and list_images() == lists and
         sha(config) == saved and sha(JOURNAL) == wal and
         (after_foreign.returncode, after_foreign.stdout, after_foreign.stderr) ==
         (foreign.returncode, foreign.stdout, foreign.stderr) and
         raw == durable._bytes({**observed, **durable.native_capture_context()}),
         'STAGE10_PRODUCT_CAPTURE_POSTIMAGE_DRIFT')
    print('S13_C4_STAGE10_NATIVE=PASS_STALE_CONFIG_SELECTIVE_CAPTURE_ORIGINAL_FD9_FD3_FD4', flush=True)
    print('S13_C4_STAGE10_NATIVE_NO_FD4=PASS_NO_PUBLICATION', flush=True)
    return observed


def before_reboot():
    preflight()
    store = durable.DurableStore()
    need(not store.pending(), "PREEXISTING_DURABLE_LAB_OBLIGATION")
    job = "job.C4STOP" + SHA[:12]
    initial = capture_product_stage10(job, store, evidence())
    need(initial["state"] == "STOPPED" and
         initial["child_running"] is False and
         initial["supervisor_running"] is False and
         initial["normal_firewall_hash"] == "empty" and
         initial.get("bound_auto") is None and
         not PID.exists() and not PID.is_symlink(), "NOT_VERIFIED_STOPPED")
    boot = durable.kernel_boot_id()
    context = durable.native_capture_context()
    need(context["kernel_boot_id"] == boot and
         context["common_journal_sha256"] is not None,
         "NOT_ORIGINAL_STOPPED_COMMON_JOURNAL")
    snapshot = {**initial, **context}
    durable._valid_snapshot(snapshot)
    pending = store.pending_context()
    need(pending.get("pending") == {
         "kind": "automated", "job": job, "initial_state": "STOPPED",
         "origin_sha256": hashlib.sha256(durable._bytes(snapshot)).hexdigest(),
         "intents": []}, "PREBOOT_DURABLE_PENDING_DRIFT")
    witness = {"schema": 1, "source_sha": SHA, "job": job,
               "kernel_boot_id": boot,
               "common_journal_sha256": context["common_journal_sha256"],
               "initial_semantic_sha256": hashlib.sha256(
                   durable._bytes(initial)).hexdigest(),
               "journal_image_sha256": sha(JOURNAL),
               **config_semantic_fingerprints(Path("/conf/config.xml").read_bytes()),
               "model_path_inventory": model_path_inventory(Path("/conf/config.xml").read_bytes()),
               "model_versionless_config_sha256": version_metadata_only_footprint(
                   Path("/conf/config.xml").read_bytes())["full_digest"],
               "preboot_version_matches_schema": root_version_matches_declared_schema(
                   Path("/conf/config.xml").read_bytes(), installed_model_schema()),
               "config_scope_inventory": config_scope_inventory(
                   Path("/conf/config.xml").read_bytes()),
               "root_attribute_index": zapret_root_attribute_index(
                   Path("/conf/config.xml").read_bytes()),
               "sorted_metadata_config_sha256": sorted_metadata_only_footprint(
                   Path("/conf/config.xml").read_bytes()),
               "bounded_metadata_config_sha256": bounded_boot_metadata_digest(
                   Path("/conf/config.xml").read_bytes(), installed_model_schema()),
               "rendered_config_inventory": rendered_inventory(RENDERED.read_bytes()),
               "rendered_expected_fixture": controlled_fixture_predicates(
                   RENDERED.read_bytes()),
               "sealed_original_template": sealed_common_template_probe()}
    need(witness["rendered_config_inventory"]["full_sha256"] ==
         initial["effective_config_hash"], "PREBOOT_RENDERED_CONFIG_HASH_NOT_SEALED")
    write_witness(witness)
    install_passive_boot_observers()
    os.sync()
    print("S13_C4_REBOOT_PREPARED=REAL_INSTALLED_STOPPED_PERSISTED_LAB_SNAPSHOT",
          flush=True)


def after_reboot():
    preflight()
    need(WITNESS.is_file() and not WITNESS.is_symlink() and
         WITNESS.stat().st_uid == 0 and WITNESS.stat().st_nlink == 1 and
         stat.S_IMODE(WITNESS.stat().st_mode) == 0o600,
         "PREBOOT_WITNESS_MISSING")
    witness = durable._object(WITNESS.read_bytes())
    need(set(witness) == {
        "schema", "source_sha", "job", "kernel_boot_id",
        "common_journal_sha256", "initial_semantic_sha256",
        "journal_image_sha256", "revisionless_config_sha256",
        "zapret_model_sha256", "model_path_inventory",
        "model_versionless_config_sha256", "preboot_version_matches_schema",
        "config_scope_inventory", "root_attribute_index",
        "sorted_metadata_config_sha256",
        "bounded_metadata_config_sha256", "rendered_config_inventory",
        "rendered_expected_fixture", "sealed_original_template"} and
        witness["schema"] == 1 and witness["source_sha"] == SHA,
        "WITNESS_DRIFT")
    current_boot = durable.kernel_boot_id()
    need(current_boot != witness["kernel_boot_id"],
         "NEW_GUEST_BOOT_NOT_ATTESTED")
    job = witness["job"]
    store = durable.DurableStore()
    initial, raw = store._snapshot("automated", job)
    need(initial["state"] == "STOPPED" and
         initial["kernel_boot_id"] == witness["kernel_boot_id"] and
         initial["common_journal_sha256"] == witness["common_journal_sha256"] and
         hashlib.sha256(durable._bytes({
             key: val for key, val in initial.items()
             if key not in ("kernel_boot_id", "common_journal_sha256")
         })).hexdigest() == witness["initial_semantic_sha256"] and
         sha(JOURNAL) == witness["journal_image_sha256"],
         "ORIGINAL_SNAPSHOT_OR_WAL_DRIFT")
    # Passive diagnostics only after the actual distinct-kernel, original
    # snapshot and WAL attestations above. No automatic manual recovery.
    if store.pending():
        passive_boot_diagnostics(initial)
    current_fingerprints = config_semantic_fingerprints(
        Path("/conf/config.xml").read_bytes())
    for category in ("revisionless_config_sha256", "zapret_model_sha256"):
        print("S13_C4_REBOOT_" + category.upper() + "=" +
              ("MATCH" if current_fingerprints[category] == witness[category]
               else "DRIFT"), flush=True)
    # The existing cold gate remains strict and may refuse. This is a
    # disposable diagnostic only: no Config value or SHA is logged, and this
    # comparison can NEVER authorize recovery or weaken _same_semantics.
    changed_paths = model_path_changes(
        witness["model_path_inventory"],
        model_path_inventory(Path("/conf/config.xml").read_bytes()))
    print("S13_C4_REBOOT_MODEL_PATH_DELTA=" +
          json.dumps(changed_paths, sort_keys=True, separators=(",", ":")),
          flush=True)
    full_after = Path("/conf/config.xml").read_bytes()
    model_after = installed_model_schema()
    without_metadata = version_metadata_only_footprint(full_after)
    print("S13_C4_REBOOT_VERSIONLESS_CONFIG=" +
          ("MATCH" if without_metadata["full_digest"] ==
           witness["model_versionless_config_sha256"] else "DRIFT"), flush=True)
    print("S13_C4_REBOOT_SCHEMA_VERSION_AFTER=" +
          ("MATCH" if root_version_matches_declared_schema(
              full_after, model_after) else "DRIFT"), flush=True)
    print("S13_C4_REBOOT_SCHEMA_VERSION_BEFORE=" +
          ("MATCH" if witness["preboot_version_matches_schema"]
           else "DRIFT"), flush=True)
    changed_scopes = config_scope_changes(
        witness["config_scope_inventory"], config_scope_inventory(full_after))
    print("S13_C4_REBOOT_CONFIG_SCOPE_DELTA=" +
          json.dumps(changed_scopes, sort_keys=True, separators=(",", ":")),
          flush=True)
    attribute_change = root_attribute_changes(
        witness["root_attribute_index"], zapret_root_attribute_index(full_after))
    print("S13_C4_REBOOT_ROOT_ATTR_DELTA=" +
          json.dumps(attribute_change, sort_keys=True, separators=(",", ":")),
          flush=True)
    print("S13_C4_REBOOT_SORTED_METADATA_CONFIG=" +
          ("MATCH" if sorted_metadata_only_footprint(full_after) ==
           witness["sorted_metadata_config_sha256"] else "DRIFT"), flush=True)
    try:
        metadata_digest = bounded_boot_metadata_digest(full_after, model_after)
        print("S13_C4_REBOOT_BOUNDED_BOOT_METADATA_CONFIG=" +
              ("MATCH" if metadata_digest ==
               witness["bounded_metadata_config_sha256"] else "DRIFT"),
              flush=True)
    except InventoryRefused as reason:
        code = str(reason)
        if not re.fullmatch(r"[a-z][a-z0-9-]{2,64}", code):
            code = "unclassified"
        print("S13_C4_REBOOT_BOUNDED_BOOT_METADATA_REFUSED=" + code, flush=True)
    rendered_after_bytes = RENDERED.read_bytes()
    rendered_after = rendered_inventory(rendered_after_bytes)
    expected_after = controlled_fixture_predicates(rendered_after_bytes)
    print("S13_C4_REBOOT_CONTROLLED_RENDERED_EXPECTED=" +
          json.dumps({"before": witness["rendered_expected_fixture"],
                      "after": expected_after}, sort_keys=True,
                     separators=(",", ":")), flush=True)
    boot_runtime_hashes = {}
    for label in ("before", "after"):
        witness_path = ROOT / f"s13-c4-boot-{label}.rendered-sha256"
        if (witness_path.is_file() and not witness_path.is_symlink() and
            witness_path.stat().st_uid == 0 and
            witness_path.stat().st_nlink == 1 and
            stat.S_IMODE(witness_path.stat().st_mode) == 0o600):
            value = witness_path.read_text("ascii").strip()
            boot_runtime_hashes[label] = value if re.fullmatch(
                r"[0-9a-f]{64}", value) else None
        else:
            boot_runtime_hashes[label] = None
    preboot_digest = witness["rendered_config_inventory"]["full_sha256"]
    phase = {
        "before_equals_initial":
            (boot_runtime_hashes["before"] == preboot_digest
             if boot_runtime_hashes["before"] is not None else None),
        "after_equals_initial":
            (boot_runtime_hashes["after"] == preboot_digest
             if boot_runtime_hashes["after"] is not None else None),
        "before_equals_after":
            (boot_runtime_hashes["before"] == boot_runtime_hashes["after"]
             if all(boot_runtime_hashes.values()) else None),
        "after_equals_observed":
            (boot_runtime_hashes["after"] == rendered_after["full_sha256"]
             if boot_runtime_hashes["after"] is not None else None)
    }
    print("S13_C4_REBOOT_RENDERED_BOOT_PHASE=" +
          json.dumps(phase, sort_keys=True, separators=(",", ":")), flush=True)
    template_post = sealed_common_template_probe()
    template_initial = witness["sealed_original_template"]
    need(template_post["owner_id"] == template_initial["owner_id"] and
         template_post["digest"] == template_initial["digest"],
         "SEALED_COMMON_TEMPLATE_OR_OWNER_DRIFT")
    template_digest = template_post["digest"]
    print("S13_C4_REBOOT_ORIGINAL_SEALED_TEMPLATE=" +
          json.dumps({
              "present": template_digest is not None,
              "template_equals_generated_preboot":
                  (template_digest == preboot_digest
                   if template_digest is not None else None),
              "template_equals_generated_postboot":
                  (template_digest == rendered_after["full_sha256"]
                   if template_digest is not None else None),
              "template_controlled_fixture": template_post["fixture"]
          }, sort_keys=True, separators=(",", ":")), flush=True)
    result = rendered_changes(witness["rendered_config_inventory"], rendered_after)
    print("S13_C4_REBOOT_RENDERED_CONFIG_DELTA=" +
          json.dumps(result, sort_keys=True, separators=(",", ":")), flush=True)
    need(store.pending() == [] and
         store.pending_context() == {"schema": 1, "pending": None},
         "ORIGINAL_BOOT_HOOK_DID_NOT_RESOLVE_STOPPED")
    folder = store._jobdir("automated", job)
    final = durable._object(store._file(folder / "lifecycle-final.json"))
    receipt = durable._object(store._file(folder / "lifecycle-restoration.json"))
    need(receipt.get("cold_recovery_boot_id") == current_boot and
         receipt.get("verified") is True and
         receipt.get("initial_state") == receipt.get("final_state") == "STOPPED" and
         receipt.get("temporary_runtime_clean") is True and
         receipt.get("strategy_unchanged") is True and
         durable._same_semantics(initial, final) and
         store._resolved("automated", job, initial, raw, final, receipt),
         "COLD_STOPPED_RESTORATION_NOT_AUTHENTICATED")
    observed = evidence()
    need(observed["state"] == "STOPPED" and
         observed["child_running"] is False and
         observed["supervisor_running"] is False and
         observed["normal_firewall_hash"] == "empty" and
         not PID.exists() and not PID.is_symlink() and
         durable._same_semantics(initial, observed) and
         sha(JOURNAL) == witness["journal_image_sha256"],
         "BOOT_UNAUTHORIZED_START_OR_DRIFT")
    print("S13_C4_REBOOT_DISTINCT_KERNEL=PASS", flush=True)
    print("S13_C4_REBOOT_DURABLE_STOPPED_RECEIPT=PASS", flush=True)
    print("S13_C4_REBOOT_NO_ORDINARY_AUTO_START=PASS", flush=True)
    print("S13_C4_REBOOT_NATIVE=PASS_REAL_INSTALLED_BOOT_HOOK_STOPPED_WAL",
          flush=True)


def observer_refusal(error):
    """Disposable CI only: fixed source/function/line and exception category.

    Never report an exception's message, filename, arguments, or locals.
    The outer native scope already excludes real owner appliances.
    """
    kinds = {FileNotFoundError: 'missing-file', PermissionError: 'permission',
             OSError: 'os-error', KeyError: 'key-error', ValueError: 'value-error',
             subprocess.TimeoutExpired: 'timeout', subprocess.SubprocessError: 'subprocess'}
    kind = next((label for cls, label in kinds.items() if isinstance(error, cls)), 'other')
    code = getattr(error, 'errno', None)
    code = code if type(code) is int and 0 <= code <= 255 else 0
    scopes = {'preflight', 'evidence', 'sha', 'before_reboot', 'after_reboot',
              'capture_product_stage10', 'list_images', 'sealed_common_template_probe',
              'write_witness', 'install_passive_boot_observers'}
    frames = []
    trace = error.__traceback__
    while trace is not None:
        frame = trace.tb_frame
        name = frame.f_code.co_name
        if (Path(frame.f_code.co_filename).name == Path(__file__).name and
                name in scopes and 0 < trace.tb_lineno <= 99999):
            frames.append(name + ':' + str(trace.tb_lineno))
        trace = trace.tb_next
    return 'S13_C4_REBOOT_OBSERVER_DIAG=' + kind + ':' + str(code) + ':' + ','.join(frames[-6:])


def stage10_failure_diagnostic(result):
    """Fixed source-owned points only, never raw native stderr or paths."""
    report = {"returncode": result.returncode, "phase": "unknown",
              "stop_failure": "unknown", "epoch_points": [], "durable_points": []}
    phases = {"capture", "initial-state", "stop", "done"}
    epoch = {"unclassified", "partial-owner", "state", "running-owner",
             "restored-owner", "stopped-owner", "retired-ready",
             "epoch-identity", "force-state", "inert-producer"}
    durable_points = {
        "native-error", "bound-capture-original-preflight",
        "bound-capture-before-config-lock", "bound-capture-joined-receipt",
        "bound-capture-queue-owner", "bound-capture-queue-generation",
        "bound-capture-lock-input", "bound-capture-owner-drift",
        "bound-capture-config-wal-drift", "bound-capture-candidate-drift",
        "bound-capture-running-owner", "bound-capture-ipfw-evidence",
        "bound-capture-config-owner", "bound-capture-config-raced",
        "bound-capture-not-stopped", "bound-capture-wal-required",
        "bound-capture-preimage-drift", "bound-capture-canonical-publication",
        "bound-capture-semantic-drift", "bound-capture-before-durable-drift",
        "bound-capture-durable-readback", "foreign-pending-transaction",
        "cold-lab-residue", "cold-semantic-evidence", "pending-restoration",
        "kernel-boot-id-unavailable", "cold-recovery-required",
        "invalid-action", "not-unresolved", "transition-not-authorized",
        "invalid-transition-intent", "transition-already-attempted",
        "start-without-stop-intent", "stop-after-transition",
        "transition-readback", "nonpersistent-storage"}
    for row in result.stderr[-65536:].splitlines():
        # Reject malformed or non-ASCII lines, and never emit unknown values.
        try:
            line = row.decode("ascii")
        except UnicodeError:
            continue
        key, sep, value = line.partition("=")
        if not sep:
            continue
        if key == "S13_C4_STAGE10_EXIT":
            phase, _, rc = value.partition(":")
            if phase in phases and rc == str(result.returncode):
                report["phase"] = phase
        elif key == "S13_C4_STAGE10_STOP_FAILURE":
            if re.fullmatch(r"(?:status|command):(?:[0-9]|[1-9][0-9]|1[0-9]{2}|2[0-4][0-9]|25[0-5])", value):
                report["stop_failure"] = value
        elif key == "S11_EPOCH_REFUSAL_POINT" and value in epoch:
            if value not in report["epoch_points"]:
                report["epoch_points"].append(value)
        elif key in ("S13_LAB_DURABLE_CAPTURE_REFUSED", "S13_LAB_DURABLE_AUTHORIZE_REFUSED") and value in durable_points:
            if value not in report["durable_points"]:
                report["durable_points"].append(value)
    return report


def before_running_reboot():
    """Actual Stage10 and original guarded Stop; no recovery before reboot."""
    preflight()
    store = durable.DurableStore()
    need(not store.pending(), "RUNNING_PREEXISTING_OBLIGATION")
    job = "job.C4RUN" + SHA[:12]
    owner, initial = durable.native_cold_bound_evidence('RUNNING')
    saved = Path("/conf/config.xml").read_bytes()
    model = installed_model_schema()
    context = durable.native_capture_context()
    canonical = sealed_common_template_probe()
    print("S13_C4_RUNNING_INITIAL_RENDER=" +
          ("CANONICAL" if initial["effective_config_hash"] == canonical["digest"] else "STALE"),
          flush=True)
    script = r'''
set -eu
SCRIPT_DIR=/usr/local/opnsense/scripts/OPNsense/Zapret
STRATEGY_LAB_JQ=/usr/local/bin/jq
STRATEGY_LAB_DURABLE_OWNER=1
STRATEGY_LAB_LIFECYCLE_OWNER=1
JOB_ID="$1"
JOB_DIR="$2"
export STRATEGY_LAB_DURABLE_OWNER STRATEGY_LAB_LIFECYCLE_OWNER JOB_ID JOB_DIR
strategy_lab_status_file(){ printf '%s/status.json\n' "$JOB_DIR"; }
strategy_lab_set_json_field(){
    [ "$1" = "$JOB_ID" ] && [ "$2" = lifecycle_snapshot ] || return 1
    cp "$3" "$JOB_DIR/status-projection.json"
}
. "$SCRIPT_DIR/strategy_lab/lifecycle.sh"
# Keep the original errexit behavior; do not wrap the real functions
# in a conditional that changes shell failure semantics.
_c4_phase=capture
trap '_c4_rc=$?; printf "S13_C4_STAGE10_EXIT=%s:%s\n" "$_c4_phase" "$_c4_rc" >&2; printf "S13_C4_STAGE10_STOP_FAILURE=%s\n" "${STRATEGY_LAB_STOP_FAILURE:-unknown}" >&2' EXIT
strategy_lab_capture_initial_service_state
_c4_phase=initial-state
[ "$STRATEGY_LAB_INITIAL_SERVICE_STATE" = RUNNING ]
[ "$STRATEGY_LAB_INITIAL_EVIDENCE_SOURCE" = zapret_service ]
_c4_phase=stop
strategy_lab_stop_normal_service
_c4_phase=done
'''
    with tempfile.TemporaryDirectory(prefix='s13-c4-running-', dir='/var/tmp') as directory:
        result = subprocess.run(['/bin/sh', '-c', script, 'c4-running', job, directory],
                                pass_fds=(9,), capture_output=True, check=False)
        if result.returncode != 0:
            print("S13_C4_RUNNING_STAGE10_DIAGNOSTIC=" +
                  json.dumps(stage10_failure_diagnostic(result), sort_keys=True), flush=True)
        need(result.returncode == 0, "RUNNING_ACTUAL_STAGE10_STOP_REFUSED")
        raw = store.read_pending('automated', job)
        need(raw is not None and raw == (Path(directory) / 'lifecycle-snapshot.json').read_bytes() ==
             (Path(directory) / 'status-projection.json').read_bytes(),
             "RUNNING_ACTUAL_STAGE10_PROJECTION_DRIFT")
    stopped_owner, stopped = durable.native_cold_bound_evidence('STOPPED')
    snapshot = durable._object(raw)
    expected = {**initial, **context, 'effective_config_hash': canonical['digest']}
    need(canonical['digest'] is not None and snapshot == expected and stopped_owner == owner and
         stopped['runtime_args_hash'] == initial['runtime_args_hash'] and
         stopped['effective_config_hash'] == canonical['digest'] == sha(RENDERED) and
         durable.native_capture_context() == context and
         Path("/conf/config.xml").read_bytes() == saved and
         store.pending_context()['pending']['intents'] == ['stop'],
         "RUNNING_PREBOOT_STOP_OR_CAPTURE_DRIFT")
    write_witness({"schema": 1, "source_sha": SHA, "job": job, "origin_sha256": durable._hash(raw),
                   "kernel_boot_id": context["kernel_boot_id"],
                   "config_identity": bounded_boot_metadata_digest(saved, model)})
    install_passive_boot_observers()
    os.sync()
    print("S13_C4_RUNNING_PREPARED=PASS_ACTUAL_STAGE10_AND_ORIGINAL_STOP", flush=True)


def after_running_reboot():
    """Passive evidence of actual boot-hook restoration, never invoke Start."""
    preflight()
    store = durable.DurableStore()
    witness = durable._object(store._file(WITNESS))
    job = "job.C4RUN" + SHA[:12]
    initial, raw = store._snapshot('automated', job)
    boot = durable.kernel_boot_id()
    need(witness["schema"] == 1 and witness["source_sha"] == SHA and witness["job"] == job and
         witness["origin_sha256"] == durable._hash(raw) and
         witness["kernel_boot_id"] == initial["kernel_boot_id"] and boot != initial["kernel_boot_id"],
         "RUNNING_PREBOOT_WITNESS_DRIFT")
    print("S13_C4_RUNNING_DISTINCT_KERNEL=PASS", flush=True)
    if store.pending():
        current = evidence()
        print("S13_C4_RUNNING_PENDING_STATE=" + current["state"], flush=True)
        print("S13_C4_RUNNING_RENDER_MATCH=" +
              ("YES" if current["effective_config_hash"] == initial["effective_config_hash"] else "NO"),
              flush=True)
        print("S13_C4_RUNNING_PENDING_INTENTS=" +
              ",".join(store.pending_context()["pending"]["intents"]), flush=True)
    need(not store.pending(), "RUNNING_BOOT_HOOK_RECEIPT_MISSING")
    folder = store._jobdir('automated', job)
    final = durable._object(store._file(folder / 'lifecycle-final.json'))
    receipt = durable._object(store._file(folder / 'lifecycle-restoration.json'))
    owner, observed = durable.native_cold_bound_evidence('RUNNING')
    need(final == observed and durable._same_semantics(initial, final) and
         owner == final['bound_auto']['owner_id'] and
         final['bound_auto']['previous_id'] == initial['bound_auto']['owner_id'] and
         owner != initial['bound_auto']['owner_id'] and
         store._check_intents('automated', job, initial, raw, folder) == {'stop', 'start'} and
         receipt.get('cold_recovery_boot_id') == boot and
         store._resolved('automated', job, initial, raw, final, receipt) and
         bounded_boot_metadata_digest(Path("/conf/config.xml").read_bytes(), installed_model_schema()) ==
         witness["config_identity"], "RUNNING_BOOT_RECEIPT_OR_OWNER_DRIFT")
    print("S13_C4_RUNNING_NATIVE=PASS_REAL_BOOT_DIRECT_SUCCESSOR_AND_RECEIPT", flush=True)


def main():
    need(len(sys.argv) == 2, "ARGS")
    if sys.argv[1] == "--seed":
        seed_real_stopped()
    elif sys.argv[1] == "--seed-running":
        seed_real_stopped(running=True)
    elif sys.argv[1] == "--prepare-running":
        before_running_reboot()
    elif sys.argv[1] == "--verify-running":
        after_running_reboot()
    elif sys.argv[1] == "--prepare":
        before_reboot()
    elif sys.argv[1] == "--verify":
        after_reboot()
    else:
        raise RuntimeError("S13_C4_REBOOT_REFUSED=ARGS")


if __name__ == "__main__":
    try:
        main()
    except InventoryRefused as error:
        reason = str(error)
        if reason not in ("config-scope-bounds", "config-xml-size",
                          "config-root", "config-zapret-unique",
                          "config-xml-parse", "scope-schema",
                          "scope-digest", "config-scope-path-collision"):
            reason = "unclassified"
        print("S13_C4_REBOOT_SCOPE_REFUSED=" + reason, flush=True)
        print("S13_C4_REBOOT_NATIVE=REFUSED", flush=True)
        sys.exit(1)
    except RuntimeError as error:
        # Native CI may report only a bounded, fixed classification. Never
        # echo raw Config/WAL, Python exception context, shell argv or paths.
        code = str(error)
        if re.fullmatch(r"S13_C4_REBOOT_REFUSED=[A-Z0-9_]{3,96}", code):
            print(code, flush=True)
        elif re.fullmatch(r"[a-z][a-z0-9-]{2,64}", code):
            print("S13_C4_REBOOT_DURABLE_REASON=" + code, flush=True)
        else:
            print("S13_C4_REBOOT_REFUSED=UNCLASSIFIED_RUNTIME", flush=True)
        print("S13_C4_REBOOT_NATIVE=REFUSED", flush=True)
        sys.exit(1)
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        print(observer_refusal(error), flush=True)
        print("S13_C4_REBOOT_REFUSED=UNCLASSIFIED_OBSERVER", flush=True)
        print("S13_C4_REBOOT_NATIVE=REFUSED", flush=True)
        sys.exit(1)
