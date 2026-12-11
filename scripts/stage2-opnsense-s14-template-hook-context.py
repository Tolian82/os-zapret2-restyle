#!/usr/bin/env python3
"""Disposable S14 isolation of the actual post-init POST_INSTALL shell section.

Not pkg installation: registration, package metadata and private curl are absent.
No runtime Start/Stop, purge deployment, protected update or IPFW mutation.
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location(
    "s14_template_isolation", HERE / "stage2-opnsense-s14-template-isolation.py")
base = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(base)
HOOK = base.ROOT / "pkg/+POST_INSTALL"
EXTRAS = (
    (base.SRC / "service/conf/actions.d/actions_zapret.conf",
     Path("/usr/local/opnsense/service/conf/actions.d/actions_zapret.conf")),
    (base.ROOT / "src/etc/inc/plugins.inc.d/zapret.inc",
     Path("/usr/local/etc/inc/plugins.inc.d/zapret.inc")),
)
MARKERS = (
    ("configd", "ERROR: running OPNsense configd watcher pid file is unavailable"),
    ("configd", "ERROR: OPNsense configd watcher pid is invalid"),
    ("configd", "ERROR: OPNsense configd watcher is not running"),
    ("configd", "ERROR: configd worker could not be identified"),
    ("configd", "ERROR: OPNsense configd worker could not be identified"),
    ("configd", "ERROR: OPNsense configd worker could not be reloaded"),
    ("configd", "ERROR: OPNsense configd watcher stopped during action reload"),
    ("configd", "ERROR: replacement configd worker did not become ready"),
    ("configure-plugins", "ERROR: OPNsense POST_INSTALL plugin configuration failed"),
    ("template", "ERROR: OPNsense Zapret template could not be rendered after plugin installation"),
)


def between(source, first, last):
    base.need(source.count(first) == 1 and source.count(last) == 1,
              "HOOK_SECTION_BOUNDARY_CHANGED")
    start = source.index(first)
    end = source.index(last)
    base.need(start < end, "HOOK_SECTION_ORDER_CHANGED")
    return source[start:end]


def exact_section(source):
    variables = between(source, 'SERVICE_SCRIPT="${SERVICE_SCRIPT:-', '\n# G10A owner contract:')
    worker = between(source, 'reload_configd_actions()\n{', '\n[ -x "${FIRMWARE_REGISTER}" ]')
    section = between(source, '[ -x "${CONFIGCTL}" ] || {', '\nrestore_running_state=0')
    base.need(section.count('if ! reload_configd_actions; then') == 1 and
              section.count('if ! "${CONFIGURE_PLUGINS}" POST_INSTALL; then') == 1 and
              section.count('template_output=$("${CONFIGCTL}" template reload OPNsense/Zapret 2>&1)') == 1,
              "HOOK_SECTION_ACTIONS_CHANGED")
    return variables + "\n" + worker + "\n" + section + "\n"


def report(output):
    lines = set(output.splitlines())
    stages = {stage for stage, marker in MARKERS if marker in lines}
    rc = {int(m.group(1)) for line in lines
          if (m := re.fullmatch(r"zapret-pkg-postinstall-template-rc=([0-9]{1,3})", line))
          and int(m.group(1)) <= 255}
    replies = {m.group(1) for line in lines if (m := re.fullmatch(
        r"zapret-pkg-postinstall-template-reply=(unexpected-rc|engine-err|execute-error|empty|other)", line))}
    return {"refusal_stage": next(iter(stages)) if len(stages) == 1 else "unknown",
            "template_rc": next(iter(rc)) if len(rc) == 1 else None,
            "template_reply": next(iter(replies)) if len(replies) == 1 else "not-observed"}


def shell_syntax(script):
    result = subprocess.run(["/bin/sh", "-n"], input=script, text=True,
                            capture_output=True, timeout=10)
    base.need(result.returncode == 0, "EXTRACTED_SHELL_SYNTAX_REFUSED")


def self_test():
    shell_syntax(exact_section(HOOK.read_text(encoding="utf-8")))
    sample = "\n".join([MARKERS[-1][1], "zapret-pkg-postinstall-template-rc=0",
                        "zapret-pkg-postinstall-template-reply=engine-err", "private value"])
    assert report(sample) == {"refusal_stage": "template", "template_rc": 0,
                              "template_reply": "engine-err"}
    assert report(sample + "\nzapret-pkg-postinstall-template-rc=1")["template_rc"] is None
    assert report("private value") == {"refusal_stage": "unknown", "template_rc": None,
                                       "template_reply": "not-observed"}
    print("S14_TEMPLATE_HOOK_CONTEXT_SELFTEST=PASS")


def main():
    base.need(os.environ.get("GITHUB_ACTIONS") == "true" and
              os.environ.get("ZAPRET2_S14_TEMPLATE_ISOLATION") == "1" and
              os.geteuid() == 0 and os.uname().sysname == "FreeBSD" and
              Path("/usr/local/opnsense").is_dir(), "DISPOSABLE_OPNSENSE_ONLY")
    script = exact_section(HOOK.read_text(encoding="utf-8"))
    shell_syntax(script)
    base.need(base.CONFIG.is_file() and not base.CONFIG.is_symlink(), "GUEST_CONFIG_NOT_PRESENT")
    base.need(base.run(["/usr/sbin/pkg", "info", "-e", "os-zapret2-restyle"], timeout=15).returncode == 1,
              "GUEST_PLUGIN_NOT_ABSENT")
    base.need(not ET.parse(base.CONFIG).getroot().findall("./OPNsense/Zapret"),
              "GUEST_ZAPRET_CONFIG_NOT_EMPTY")
    outputs = [base.OUT / name for name in ("zapret.conf", "hostlist.txt", "hostlist-exclude.txt")]
    base.need(all(not p.exists() and not p.is_symlink() for p in outputs), "GUEST_TEMPLATE_OUTPUTS_NOT_PRISTINE")
    base.copy_exact_sources()
    for src, dst in EXTRAS:
        base.need(src.is_file() and not src.is_symlink() and not dst.exists() and not dst.is_symlink(),
                  "GUEST_EXTRA_SOURCE_NOT_PRISTINE")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        base.need(dst.read_bytes() == src.read_bytes(), "EXACT_EXTRA_SOURCE_COPY_FAILED")
    init = base.run(["/usr/local/bin/php", str(base.INITIALIZER)], timeout=45)
    base.need(init.returncode == 0 and init.stdout.strip() == "zapret-config=initialized",
              "ORIGINAL_FIRST_CONFIG_INIT_REFUSED")
    base.need(len(ET.parse(base.CONFIG).getroot().findall("./OPNsense/Zapret")) == 1,
              "INITIALIZED_MODEL_MISSING")
    # Use the original defaults, not inherited caller override variables.
    env = dict(os.environ)
    for key in re.findall(r'(?m)^([A-Z][A-Z_0-9]*)="\$\{\1:-', script):
        env.pop(key, None)
    actual = subprocess.run(["/bin/sh", "-c", script], env=env, text=True,
                            capture_output=True, timeout=100, check=False)
    result = {"hook_section_rc": actual.returncode, "native_pkg_installed": False,
              "firmware_registration_tested": False, "curl_dependency_needed": False,
              "original_hook_section_executed": True, "exact_staged_files": 9}
    if actual.returncode != 0:
        output = actual.stdout + "\n" + actual.stderr
        result.update(report(output))
        if result["refusal_stage"] == "template":
            result.update(base.classifier(output))
        print("S14_TEMPLATE_HOOK_CONTEXT=REFUSED:" + json.dumps(result, sort_keys=True))
        return 2
    base.need(all(p.is_file() and not p.is_symlink() for p in outputs) and
              (base.OUT / "zapret.conf").stat().st_size > 0, "NATIVE_TEMPLATE_OUTPUTS_NOT_GENERATED")
    print("S14_TEMPLATE_HOOK_CONTEXT=" + json.dumps(dict(result,
          status="PASS_ORIGINAL_CONFIGD_RELOAD_CONFIGURE_TEMPLATE_SECTION_NO_PKG"), sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--self-test"]:
            self_test()
        elif len(sys.argv) == 1:
            sys.exit(main())
        else:
            sys.exit(64)
    except (base.Refusal, OSError, ValueError, ET.ParseError, subprocess.SubprocessError) as exc:
        code = str(exc) if isinstance(exc, base.Refusal) else "PROBE_UNAVAILABLE"
        print("S14_TEMPLATE_HOOK_CONTEXT=REFUSED:" + code, file=sys.stderr)
        sys.exit(2)
