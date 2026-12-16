#!/usr/bin/env python3
"""S05e2: execute original Apply runtime shell and audit private GUI source path."""
from pathlib import Path
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
runtime = (ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend/apply_runtime.sh").read_text()
firewall = (ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend/firewall.sh").read_text()
api = ROOT / "src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api"
settings = (api / "SettingsController.php").read_text()
voice = (api / "VoiceController.php").read_text()
general = (ROOT / "src/opnsense/mvc/app/views/OPNsense/Zapret/general.volt").read_text()
voice_gui = (ROOT / "src/opnsense/mvc/app/views/OPNsense/Zapret/voice.volt").read_text()
service = (ROOT / "src/opnsense/scripts/OPNsense/Zapret/zapret_service.sh").read_text()

def need(ok, case):
    if not ok:
        raise SystemExit("S05E2_REFUSED=" + case)

def actual(name):
    a = runtime.index(name + "()\n{")
    return runtime[a:runtime.index("\n}\n", a)+2]

# Exercise the ACTUAL wrapper with a separate Python exit/marker. The wrapper
# must keep the fixed receipt in shell scope and never echo untrusted stdout.
def actual_firewall():
    a = firewall.index("firewall_shared_runtime()\n{")
    return firewall[a:firewall.index("\n}\n", a)+2]

with tempfile.TemporaryDirectory() as temp:
    fake = Path(temp) / "fake-python"
    fake.write_text("""#!/bin/sh
case "$FAKE_RESULT" in
    typed) printf '%s\\n' 'ipfw-attach-failure=rule-add-rejected'; exit 1 ;;
    excerpt) printf '%s\\n' 'ipfw-attach-failure=rule-add-rejected:stderr=invalid-argument'; exit 1 ;;
    forged) printf '%s\\n' 'ipfw-attach-failure=rule-add-rejected:stderr=private.example'; exit 1 ;;
    duplicate) printf '%s\\n' 'ipfw-attach-failure=rule-add-rejected:stderr=invalid-argument' 'extra'; exit 1 ;;
    extra) printf '%s\\n' 'ipfw-attach-failure=rule-add-rejected private'; exit 1 ;;
    generic) exit 1 ;;
    success) exit 0 ;;
esac
""")
    fake.chmod(0o700)
    for response, expected, excerpt in (
        ("typed", "rule-add-rejected", ""),
        ("excerpt", "rule-add-rejected", "invalid-argument"),
        ("forged", "", ""), ("duplicate", "", ""),
        ("extra", "", ""), ("generic", "", ""), ("success", "", ""),
    ):
        fixture = (actual_firewall() + "\n" +
                   "PYTHON_BIN=" + shlex.quote(str(fake)) + "\n" +
                   "BACKEND_DIR=/safe\nFAKE_RESULT=" + response + "\n" +
                   "export FAKE_RESULT\n" +
                   'FIREWALL_SHARED_ATTACH_STDERR_CODE=stale\n' +
                   'firewall_shared_runtime install /old /new; rc=$?\n' +
                   'printf "cause=%s;rc=%s;excerpt=%s\\n" "$FIREWALL_SHARED_ATTACH_CAUSE" "$rc" "$FIREWALL_SHARED_ATTACH_STDERR_CODE"\n')
        res = subprocess.run(["/bin/sh"], input=fixture, capture_output=True,
                             text=True, timeout=5)
        need(res.returncode == 0 and res.stdout.endswith(
            "cause={};rc={};excerpt={}\n".format(expected, 0 if response == "success" else 1, excerpt)),
            "REAL_WRAPPER_" + response)

source = "\n".join(actual(n) for n in (
    "apply_runtime_clear", "apply_runtime_restore_quiesce", "apply_runtime_restore",
    "apply_runtime_abort", "apply_runtime_finish_abort",
    "apply_runtime_abort_after_launcher_failure", "apply_runtime_activate_prepare",
    "apply_runtime_activate_finish", "apply_runtime_activate",
))
mark = "ipfw-attach-failure=rule-add-rejected"
need(all(mark in s for s in (firewall, settings, voice)), "LEGACY_FIXED_CAUSE_COMPATIBILITY")
need('ordinary-apply-failure "$_shared_apply_id" "$_shared_apply_page" rule-add-rejected' in service,
     "ORIGINAL_TYPED_CAUSE_CHAIN")
envelope = (api / "SharedApplyEnvelope.php").read_text()
status = (ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend/status_error_original.py").read_text()
need("zapret-api-apply-diagnostic-v1=" in envelope and "zapret-api-apply-diagnostic-v1=" in status
     and "IPFW_ATTACH_FAILED" in envelope and "IPFW_ATTACH_FAILED" in status,
     "TYPED_RECEIPT_CONTRACT")
need("SharedApplyEnvelope::failureFromReceipt($response, 'strategies')" in settings
     and "SharedApplyEnvelope::failureFromReceipt($output, 'voice')" in voice,
     "SAME_REQUEST_API_CONSUMER")
need(all("ipfw-attach-failed" in s for s in (settings, voice, general, voice_gui)),
     "GUI_ALLOWED_CAUSE")
need(all("IPFW отклонил правило" in s for s in (general, voice_gui)),
     "RUSSIAN_LOCALIZATION")
need("record-ipfw-attach" in service and "record-ipfw-attach" not in runtime,
     "ONE_ORIGINAL_FD9_WRITER")

with tempfile.TemporaryDirectory() as tmp:
    active = Path(tmp) / "active"
    active.mkdir()
    (active / "dvtws.args").write_text("--filter-tcp=443\n")
    for mode, verify_error, restore_error, expected in (
        ("typed", "0", "0", (1, "rule-add-rejected", "")),
        ("excerpt", "0", "0", (1, "rule-add-rejected", "invalid-argument")),
        ("generic", "0", "0", (1, "", "")),
        ("contaminated", "0", "0", (1, "", "")),
        ("excerpt", "1", "0", (70, "", "")),
        ("excerpt", "0", "1", (70, "", "")),
        ("success", "0", "0", (0, "", "")),
    ):
        stubs = """
ACTIVE_DIR=__ACTIVE__
DVTWS_BIN=/test/dvtws2
CHILD_PIDFILE=/test/dvtws2.pid
DVTWS_LOG=/test/log
MODE=__MODE__
VERIFY_ERROR=__VERIFY__
RESTORE_ERROR=__RESTORE__
apply_runtime_preflight() {
    APPLY_CANDIDATE=$1
    APPLY_NEW_RUNNING=$2
    APPLY_OLD_RUNNING=0
    APPLY_PHASE=prepared
    APPLY_BACKUP=
    APPLY_OLD=-
    APPLY_NEW=-
    APPLY_IPFW_INSTALLED=0
    return 0
}
atomic_install_tree() { printf '%s\\n' /test/backup; }
atomic_restore_tree() { [ "$RESTORE_ERROR" != 1 ]; }
supervisor_stop() { return 0; }
supervisor_start() { return 0; }
launcher_stop() { return 0; }
supervisor_is_running() { return 1; }
launcher_is_running() { return 1; }
orchestrator_stop_processes() { return 0; }
apply_runtime_attest_engine_inventory() { return 0; }
apply_runtime_original_launcher_once() { return 0; }
common_error() { :; }
firewall_shared_runtime() {
    case "$1" in
        install)
            case "$MODE" in
                typed) FIREWALL_SHARED_ATTACH_CAUSE=rule-add-rejected; FIREWALL_SHARED_ATTACH_STDERR_CODE=; return 1 ;;
                excerpt) FIREWALL_SHARED_ATTACH_CAUSE=rule-add-rejected; FIREWALL_SHARED_ATTACH_STDERR_CODE=invalid-argument; return 1 ;;
                generic) FIREWALL_SHARED_ATTACH_CAUSE=; return 1 ;;
                contaminated) FIREWALL_SHARED_ATTACH_CAUSE=; return 1 ;;
                success) FIREWALL_SHARED_ATTACH_CAUSE=; return 0 ;;
            esac ;;
        verify) FIREWALL_SHARED_ATTACH_STDERR_CODE=other; [ "$VERIFY_ERROR" != 1 ] ;;
        verify-staged) return 0 ;;
        *) return 0 ;;
    esac
}
"""
        stubs = (stubs.replace("__ACTIVE__", shlex.quote(str(active)))
                 .replace("__MODE__", mode)
                 .replace("__VERIFY__", verify_error)
                 .replace("__RESTORE__", restore_error))
        script = (source + "\n" + stubs +
                  "\nAPPLY_IPFW_ATTACH_STDERR_CODE=stale\nif apply_runtime_activate /test/candidate 1; then code=0; else code=$?; fi\n" +
                  'printf "rc=%s;cause=%s;excerpt=%s\\n" "$code" "$APPLY_IPFW_ATTACH_FAILURE" "$APPLY_IPFW_ATTACH_STDERR_CODE"\n')
        proc = subprocess.run(["/bin/sh"], input=script, capture_output=True,
                              text=True, timeout=5)
        need(proc.returncode == 0 and not proc.stderr, "ACTUAL_FUNCTION_EXEC_" + mode)
        need(proc.stdout.endswith("rc={};cause={};excerpt={}\n".format(*expected)),
             "ACTUAL_FUNCTION_CAUSE_" + mode + "_" + verify_error + restore_error)
print("S05E2_ACTUAL_SHELL_CAUSE_RU_EN_SOURCE=PASS")
