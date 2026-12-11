#!/usr/bin/env python3
"""Disposable OPNsense template isolation, NOT a package/install acceptance.

Stage only exact tracked R3 model, initializer and template bytes. The real
stock configctl/template engine executes; no private curl, plugin pkg, FD9 or
IPFW is ever exercised. Native stdout/configd logs never leave the guest.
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

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src/opnsense"
CONFIG = Path("/conf/config.xml")
MODEL = Path("/usr/local/opnsense/mvc/app/models/OPNsense/Zapret")
TEMPLATES = Path("/usr/local/opnsense/service/templates/OPNsense/Zapret")
INITIALIZER = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/initialize_config.php")
OUT = Path("/usr/local/etc/zapret2")

FILES = (
    (SRC / "mvc/app/models/OPNsense/Zapret/Zapret.php", MODEL / "Zapret.php"),
    (SRC / "mvc/app/models/OPNsense/Zapret/Zapret.xml", MODEL / "Zapret.xml"),
    (SRC / "scripts/OPNsense/Zapret/initialize_config.php", INITIALIZER),
    *((SRC / "service/templates/OPNsense/Zapret" / name, TEMPLATES / name)
      for name in ("+TARGETS", "zapret.conf", "hostlist.txt", "hostlist-exclude.txt")),
)


class Refusal(Exception):
    pass


def need(ok, code):
    if not ok:
        raise Refusal(code)


def run(cmd, timeout=60, merge=False):
    try:
        return subprocess.run(cmd, check=False, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT if merge else subprocess.PIPE,
                              text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        raise Refusal("NATIVE_COMMAND_UNAVAILABLE_OR_TIMEOUT") from None


def copy_exact_sources():
    need(not MODEL.exists() and not MODEL.is_symlink(), "GUEST_MODEL_NOT_PRISTINE")
    need(not TEMPLATES.exists() and not TEMPLATES.is_symlink(),
         "GUEST_TEMPLATES_NOT_PRISTINE")
    need(not INITIALIZER.exists() and not INITIALIZER.is_symlink(),
         "GUEST_INITIALIZER_NOT_PRISTINE")
    for src, dst in FILES:
        need(src.is_file() and not src.is_symlink(), "CANDIDATE_FILE_MISSING")
        need(not dst.exists() and not dst.is_symlink(), "GUEST_TARGET_NOT_PRISTINE")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        need(dst.is_file() and not dst.is_symlink() and
             src.read_bytes() == dst.read_bytes(), "EXACT_SOURCE_COPY_FAILED")


def classifier(output):
    # Reuse the already SOURCE-accepted fixed-enum/schema-only classifier.
    script = ROOT / "scripts/stage2-opnsense-real-native-clean-install.py"
    spec = importlib.util.spec_from_file_location("s14_clean_install_witness", script)
    need(spec is not None and spec.loader is not None, "WITNESS_NOT_AVAILABLE")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.classify_template_failure(output, module.read_configd_template_log())


def main():
    need(os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_S14_TEMPLATE_ISOLATION") == "1" and
         os.geteuid() == 0 and os.uname().sysname == "FreeBSD" and
         Path("/usr/local/opnsense").is_dir(), "DISPOSABLE_OPNSENSE_ONLY")
    need(CONFIG.is_file() and not CONFIG.is_symlink(), "GUEST_CONFIG_NOT_PRESENT")
    pkg = run(["/usr/sbin/pkg", "info", "-e", "os-zapret2-restyle"], timeout=15)
    need(pkg.returncode == 1, "GUEST_PLUGIN_NOT_ABSENT")
    tree = ET.parse(CONFIG).getroot()
    need(not tree.findall("./OPNsense/Zapret"), "GUEST_ZAPRET_CONFIG_NOT_EMPTY")
    copy_exact_sources()
    init = run(["/usr/local/bin/php", str(INITIALIZER)], timeout=45)
    need(init.returncode == 0 and init.stdout.strip() == "zapret-config=initialized",
         "ORIGINAL_FIRST_CONFIG_INIT_REFUSED")
    need(len(ET.parse(CONFIG).getroot().findall("./OPNsense/Zapret")) == 1,
         "INITIALIZED_MODEL_MISSING")

    # Subprocess output is intentionally never printed. Python's rstrip('\n')
    # reproduces POSIX shell command substitution used by the original hook.
    actual = run(["/usr/local/sbin/configctl", "template", "reload", "OPNsense/Zapret"],
                 timeout=60, merge=True)
    response = actual.stdout.rstrip("\n")
    response_class = ("exact-ok" if response == "OK" else
                      "engine-err" if response == "ERR" else
                      "execute-error" if "Execute error" in response else
                      "empty" if response == "" else "other")
    diag = classifier(actual.stdout) if (actual.returncode != 0 or response != "OK") else {}
    result = {"configctl_rc": actual.returncode, "reply_class": response_class,
              "staged_source_model_and_template_bytes_equal": True,
              "native_pkg_installed": False, "curl_dependency_needed": False,
              **diag}
    if actual.returncode != 0 or response != "OK":
        print("S14_TEMPLATE_ISOLATION=REFUSED:" + json.dumps(result, sort_keys=True))
        return 2
    outputs = [OUT / name for name in ("zapret.conf", "hostlist.txt", "hostlist-exclude.txt")]
    need(all(p.is_file() and not p.is_symlink() for p in outputs),
         "NATIVE_TEMPLATE_OUTPUTS_NOT_GENERATED")
    need((OUT / "zapret.conf").stat().st_size > 0,
         "NATIVE_TEMPLATE_CONFIGURATION_EMPTY")
    print("S14_TEMPLATE_ISOLATION=" + json.dumps(
        dict(result, status="PASS_STOCK_OPNSENSE_RENDER_NO_PKG"), sort_keys=True))
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        assert len(FILES) == 7
        assert all(src.is_relative_to(SRC) for src, _ in FILES)
        assert all(dst.is_relative_to(Path("/usr/local/opnsense")) for _, dst in FILES)
        assert all(re.fullmatch(r"[A-Za-z0-9+._-]+", src.name) for src, _ in FILES)
        print("S14_TEMPLATE_ISOLATION_SELFTEST=PASS")
    elif len(sys.argv) != 1:
        print("S14_TEMPLATE_ISOLATION=REFUSED:INVALID_ARGUMENT", file=sys.stderr)
        sys.exit(64)
    else:
        try:
            sys.exit(main())
        except (Refusal, ValueError, ET.ParseError, OSError) as exc:
            # Refusals are fixed vocabulary; do not echo raw shell/config output.
            if isinstance(exc, Refusal):
                print("S14_TEMPLATE_ISOLATION=REFUSED:" + str(exc), file=sys.stderr)
            else:
                print("S14_TEMPLATE_ISOLATION=REFUSED:PROBE_UNAVAILABLE", file=sys.stderr)
            sys.exit(2)
