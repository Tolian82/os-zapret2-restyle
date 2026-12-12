#!/usr/bin/env python3
"""TZ6v5 S03e1: current strict CLI and historical GUI source routes.

Native mode is allowed ONLY on cold disposable FreeBSD CI, BEFORE any engine
installation. Valid mutating commands are invoked ONLY while the actual
original lockf FD9 is provably held on a private path. Help and invalid
options must return before FD9, including while it is BUSY. Read-only Status
and exact Config/IPFW fingerprints remain mandatory. No successful force,
physical transition or native GUI locale proof is claimed here.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "src/opnsense/scripts/OPNsense/Zapret"
SERVICE = SCRIPT / "zapret_service.sh"
ENGINE = Path("/usr/local/etc/zapret2/binaries/my/dvtws2")
PID = Path("/var/run/dvtws2.pid")
CONFIG = Path("/conf/config.xml")
IPFW = Path("/sbin/ipfw")
PS = Path("/bin/ps")
LOCKF = Path("/usr/bin/lockf")
CONTROLLER = ROOT / "src/opnsense/mvc/app/controllers/OPNsense/Zapret/Api/ServiceController.php"
GENERAL = ROOT / "src/opnsense/mvc/app/views/OPNsense/Zapret/general.volt"
VOICE = ROOT / "src/opnsense/mvc/app/views/OPNsense/Zapret/voice.volt"
ACTION = ROOT / "src/opnsense/service/conf/actions.d/actions_zapret.conf"


class Refusal(RuntimeError):
    pass


def check(ok: bool, code: str) -> None:
    if not ok:
        raise Refusal(code)


def cmd(args: list[str], *, env=None, timeout=10) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True,
                          env=env, timeout=timeout, check=False)


def file_digest(path: Path) -> tuple[bool, str]:
    check(not path.is_symlink(), "S03E_SYMLINK_" + path.name)
    if not path.exists():
        return False, ""
    check(path.is_file(), "S03E_FOREIGN_FILE_TYPE_" + path.name)
    return True, hashlib.sha256(path.read_bytes()).hexdigest()


def ipfw_snapshot() -> tuple[int, str, str]:
    # Cold OPNsense may not yet have the ipfw kernel module loaded.
    # Like the already accepted S03d genuine native test, retain the
    # exact (rc, stdout, stderr) as a pre/post NON-MUTATION witness.
    # Requiring rc0 here would falsely reject a healthy engine-absent
    # disposable guest before the actual CLI tests.
    p = cmd([str(IPFW), "-q", "list"])
    return p.returncode, p.stdout, p.stderr


def source_routes() -> dict:
    """Read updated PHP/Volt/configd routes; source-only evidence."""
    files = {name: path.read_text(encoding="utf-8") for name, path in
             (("controller", CONTROLLER), ("general", GENERAL),
              ("voice", VOICE), ("actions", ACTION),
              ("service", SERVICE))}
    c, g, v, a, s = (files[name] for name in
                     ("controller", "general", "voice", "actions", "service"))
    for verb in ("start", "stop", "restart"):
        check(("[{verb}]".format(verb=verb)) in a and
              ("/zapret_service.sh " + verb) in a,
              "S03E_CONFIGD_ROUTE_MISSING_" + verb)
    # S05c2b: retained WAN-first preflight, but inherited parent's configd
    # transport-only Start is replaced with original FD9 terminal receipt.
    check("public function startAction(): array" in c and
          "configdRun('zapret wan_preflight'" in c and
          "return $this->verifiedLifecycleAction('start');" in c and
          "[start_verified]" in a and
          "zapret_service.sh start --configd-receipt" in a,
          "S03E_CONTROLLER_START_VERIFIED_ROUTE_CHANGED")
    check("gettext('Select a WAN interface')" in c and
          "gettext('Selected WAN interface is not assigned or unavailable')" in c,
          "S03E_CONTROLLER_WAN_GETTEXT_CHANGED")
    check("$('#zapretServiceControl').off('click').on('click'" in g and
          "url: '/api/zapret/service/' + action" in g and
          "localizeStrategiesApplyError(message)" in g,
          "S03E_STRATEGIES_PRODUCER_CONSUMER_CHANGED")
    check("const isRussian" in g and
          "Запуск Zapret2 не подтверждён. Проверьте состояние службы и журнал." in g and
          "Zapret2 Start was not confirmed. Check the service status and log." in g,
          "S03E_STRATEGIES_RU_EN_FALLBACK_MISSING")
    # After S03e2 owner approval, Voice no longer advertises lifecycle
    # Start/Stop. This updates only source observations; the original CLI
    # RED fixture below still executes unmodified actual shell handlers.
    check('id="voiceServiceControl"' not in v and
          "$('#voiceServiceControl').on('click'" not in v and
          "url:'/api/zapret/service/' + action" not in v and
          "voiceControlPending" not in v and
          "voiceServiceState" in v and
          "voiceIPFWState" in v and
          "id=\"voiceApply\"" in v,
          "S03E_VOICE_RETIRED_BUTTON_SOURCE_CONTRACT_FAILED")
    gstart = g.index("$('#zapretServiceControl').off('click').on('click'")
    gend = g.index("$('#zapretReleaseApply').off('click').on('click'", gstart)
    gen_handler = g[gstart:gend]
    check("currentServiceState === 'started' ? 'stop' : 'start'" in gen_handler and
          ".fail(function(xhr)" in gen_handler and
          "Запуск Zapret2 не подтверждён." in gen_handler and
          "Остановка Zapret2 не подтверждена." in gen_handler and
          "Zapret2 Start was not confirmed." in gen_handler and
          "Zapret2 Stop was not confirmed." in gen_handler and
          "const message = action === 'stop' ? '' : knownStartError;" in gen_handler and
          "action === 'stop'" in gen_handler,
          "S03E_STRATEGIES_START_STOP_ACTION_FALLBACK_SOURCE_CHANGED")
    check("case \"\u0024{1:-}\" in" in s and
          "shared_apply_status_service" in s and
          "service_with_lifecycle_lock" in s,
          "S03E_SERVICE_SOURCE_BASELINE_CHANGED")
    results = {
        "configd_start_stop_restart_paths_source": True,
        "strategies_start_stop_ajax_failure_ru_en_source": True,
        "voice_lifecycle_button_retired_source": True,
        "controller_wan_gettext_to_verified_original_fd9_start_source": True,
        "strategies_stop_fallback_action_specific_source": True,
        "native_gui_click_or_translation_render_not_claimed": True,
    }
    print("S03E_SOURCE_ONLY_LIFECYCLE_ROUTES=" +
          json.dumps(results, sort_keys=True, ensure_ascii=False), flush=True)
    return results


def native_preflight() -> None:
    # BEFORE ANY process/file/kernel calls. Not runnable on owner systems.
    check(sys.platform.startswith("freebsd") and os.geteuid() == 0,
          "S03E_FREEBSD_ROOT_ONLY")
    check(os.environ.get("GITHUB_ACTIONS") == "true" and
          os.environ.get("ZAPRET2_S03E_DISPOSABLE_NATIVE") == "1" and
          Path("/usr/local/opnsense").is_dir(),
          "S03E_NATIVE_DISPOSABLE_OPT_IN_REQUIRED")
    check(all(x.is_file() for x in (SERVICE, IPFW, PS, LOCKF)),
          "S03E_NATIVE_SOURCE_TOOL_MISSING")
    check(not ENGINE.exists() and not ENGINE.is_symlink() and
          not PID.exists() and not PID.is_symlink(),
          "S03E_REFUSE_ANY_INSTALLED_OR_OWNED_DVTWS")
    ps = cmd([str(PS), "-ax", "-o", "command="])
    check(ps.returncode == 0 and
          not any("binaries/my/dvtws2" in x or
                  "strategy_lab_worker.sh" in x
                  for x in ps.stdout.splitlines()),
          "S03E_REFUSE_LIVE_ENGINE_OR_LAB_WORKER")


def invoke(args: list[str], env: dict, timeout: float = 10):
    return cmd(["/bin/sh", str(SERVICE), *args], env=env, timeout=timeout)


def assert_foreign_same(before_config, before_ipfw) -> None:
    check(file_digest(CONFIG) == before_config and
          ipfw_snapshot() == before_ipfw and
          not ENGINE.exists() and not ENGINE.is_symlink() and
          not PID.exists() and not PID.is_symlink(),
          "S03E_FOREIGN_CONFIG_IPFW_OR_ENGINE_MUTATION")


def early_cli_contract(env: dict, lock: Path) -> tuple[int, int]:
    # The same actual shell subprocess assertions are used without modules
    # on Linux and on the cold native guest, both before and during BUSY.
    before = ((lock.stat().st_ino, lock.stat().st_mtime_ns, lock.read_bytes())
              if lock.exists() else None)
    helps = (("--help",),) + tuple((verb, "--help") for verb in
                                 ("start", "stop", "restart", "reload", "status"))
    invalid = (("--help", "--force"), ("reload", "--force"),
               ("status", "--force"), ("status", "--json", "--json"),
               ("status", "--unknown"), ("reload", "--check", "--check"),
               ("start", "--unknown"), ("stop", "--check"),
               ("restart", "--help", "--unknown")) + tuple(
                   (verb, "--force", "--force") for verb in ("start", "stop", "restart"))
    for args in helps:
        p = invoke(list(args), env)
        wanted = ("start|stop|restart|reload|status" if args == ("--help",)
                  else "Usage: zapret_service.sh " + args[0])
        check(p.returncode == 0 and wanted in p.stdout and not p.stderr,
              "S03E_HELP_CONTRACT_FAILED_" + "_".join(args))
        if args[0] in ("start", "stop", "restart"):
            check("--force" in p.stdout and "verified" in p.stdout,
                  "S03E_FORCE_HELP_SCOPE_MISSING")
        if args[0] == "reload":
            check("--check [--json]" in p.stdout, "S03E_RELOAD_HELP_SCOPE_MISSING")
        if args[0] == "status":
            check("--json" in p.stdout, "S03E_STATUS_HELP_SCOPE_MISSING")
    for args in invalid:
        p = invoke(list(args), env)
        check((p.returncode, p.stdout, p.stderr.strip()) ==
              (64, "", "ERROR: INVALID_ARGUMENT"),
              "S03E_INVALID_ARGUMENT_CONTRACT_FAILED_" + "_".join(args))
    after = ((lock.stat().st_ino, lock.stat().st_mtime_ns, lock.read_bytes())
             if lock.exists() else None)
    check(before == after, "S03E_EARLY_CLI_TOUCHED_FD9")
    return len(helps), len(invalid)


def portable_early_cli() -> None:
    with tempfile.TemporaryDirectory(prefix="s03e-early-cli-") as dirname:
        root = Path(dirname)
        lock = root / "fd9"
        env = {**os.environ, "SCRIPT_DIR": str(root / "no-modules"),
               "BACKEND_DIR": str(root / "no-modules"),
               "LIFECYCLE_LOCK_FILE": str(lock)}
        helps, invalid = early_cli_contract(env, lock)
        check(not list(root.iterdir()), "S03E_EARLY_CLI_CREATED_FILES")
        lock.write_bytes(b"sentinel\n")
        check(early_cli_contract(env, lock) == (helps, invalid) and
              list(root.iterdir()) == [lock], "S03E_EARLY_CLI_CHANGED_FILES")
        print(f"S03E_PORTABLE_EARLY_CLI=PASS help={helps} invalid={invalid}")


def native_cli() -> dict:
    native_preflight()
    before_config, before_ipfw = file_digest(CONFIG), ipfw_snapshot()
    with tempfile.TemporaryDirectory(prefix="tz6v5-s03e-native-", dir="/tmp") as dirname:
        private = Path(dirname)
        lock = private / "original-fd9.lock"
        env = {**os.environ, "SCRIPT_DIR": str(SCRIPT),
               "BACKEND_DIR": str(SCRIPT / "backend"),
               "LIFECYCLE_LOCK_FILE": str(lock),
               "LOCKF_BIN": str(LOCKF),
               "PYTHONDONTWRITEBYTECODE": "1"}
        helps, invalid = early_cli_contract(env, lock)
        assert_foreign_same(before_config, before_ipfw)
        p = invoke(["unknown-verb"], env)
        check(p.returncode == 64 and "usage: zapret_service.sh" in p.stderr and
              not lock.exists(), "S03E_UNKNOWN_VERB_NOT_REFUSED")
        assert_foreign_same(before_config, before_ipfw)
        # S05c1 plain Status is read-only also for the PRIVATE original FD9
        # lock path: old stdout/rc remain, but no file is created or truncated.
        plain = invoke(["status"], env)
        check(plain.returncode == 1 and
              "zapret is not running" in plain.stdout and not lock.exists(),
              "S03E_PLAIN_COLD_STATUS_BASELINE_CHANGED")
        # S05a has intentionally turned the historic S03e JSON RED into
        # a bounded GREEN. Unsupported options are now rejected BEFORE FD9;
        # the old plain stdout/rc remain; S05c1 forbids its FD9 write.
        status_invalid = (("--force",), ("--json", "--json"), ("--unknown",))
        for opts in status_invalid:
            p = invoke(["status", *opts], env)
            check(p.returncode == 64 and not p.stdout.strip() and
                  "INVALID_ARGUMENT" in p.stderr,
                  "S03E_S05A_STATUS_INVALID_OPTIONS_NOT_REJECTED_" +
                  "_".join(opts))
            assert_foreign_same(before_config, before_ipfw)
        json_status = invoke(["status", "--json"], env)
        try:
            json_data = json.loads(json_status.stdout)
        except ValueError:
            raise Refusal("S03E_S05A_JSON_STATUS_NOT_JSON") from None
        check(json_status.returncode == 1 and
              json_data.get("runtime_state") == "STOPPED" and
              json_data.get("status_exit_code") == 1 and
              json_data.get("authorization") == "NONE" and
              json_data.get("physical_transition_allowed") is False,
              "S03E_S05A_JSON_STATUS_SOURCE_NOT_VERIFIED_STOPPED")
        assert_foreign_same(before_config, before_ipfw)
        # Positive control of real FreeBSD descriptor-only lockf.
        positive = cmd(["/bin/sh", "-c",
                        'exec 9>"$1"; /usr/bin/lockf -s -t 0 9',
                        "s03e-positive-fd9", str(lock)])
        check(positive.returncode == 0,
              "S03E_FD9_POSITIVE_CONTROL_FAILED")
        holder = subprocess.Popen(
            ["/bin/sh", "-c",
             'exec 9>"$1"; /usr/bin/lockf -s -t 0 9 || exit $?; /bin/sleep 90',
             "s03e-lock-holder", str(lock)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            ready = False
            for _ in range(30):
                check(holder.poll() is None, "S03E_FD9_OWNER_EXITED")
                contender = cmd(
                    ["/bin/sh", "-c",
                     'exec 9>"$1"; /usr/bin/lockf -s -t 0 9',
                     "s03e-lock-contender", str(lock)])
                if contender.returncode != 0:
                    ready = True
                    break
                time.sleep(0.1)
            check(ready, "S03E_FD9_BUSY_NOT_VERIFIED")
            # JSON Status must remain independent of the held lifecycle FD9,
            # without weakening the old Start/Stop/Restart lock refusal.
            locked_json = invoke(["status", "--json"], env, timeout=15)
            try:
                locked_result = json.loads(locked_json.stdout)
            except ValueError:
                raise Refusal("S03E_S05A_JSON_FAILED_WHILE_FD9_BUSY") from None
            check(locked_json.returncode == 1 and
                  locked_result.get("runtime_state") == "STOPPED" and
                  locked_result.get("authorization") == "NONE",
                  "S03E_S05A_JSON_WAITED_FOR_OR_CHANGED_FD9")
            # Help/invalid options must still bypass FD9 while it is held.
            check(early_cli_contract(env, lock) == (helps, invalid),
                  "S03E_BUSY_EARLY_CLI_CONTRACT_CHANGED")
            check(holder.poll() is None, "S03E_FD9_OWNER_LEFT_BEFORE_DENIALS")
            assert_foreign_same(before_config, before_ipfw)
            # Valid Start/Stop/Restart (including explicit force) must be
            # refused by that same real BUSY lock, not by a syntax error.
            blocked = [(verb, *opts) for verb in ("start", "stop", "restart")
                       for opts in ((), ("--force",))]
            pending = [subprocess.Popen(["/bin/sh", str(SERVICE), *args],
                       env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True)
                       for args in blocked]
            try:
                for i, p in enumerate(pending):
                    try:
                        out, err = p.communicate(timeout=39)
                    except subprocess.TimeoutExpired as exc:
                        raise Refusal("S03E_BUSY_CLI_HUNG_" +
                                      "_".join(blocked[i])) from exc
                    check(p.returncode == 75 and
                          not out.strip() and
                          "another zapret lifecycle operation is already running" in err,
                          "S03E_VALID_MUTATOR_FD9_BUSY_REFUSAL_CHANGED_" +
                          "_".join(blocked[i]) + "_rc_" + str(p.returncode))
                check(holder.poll() is None, "S03E_FD9_OWNER_LEFT_BEFORE_DENIALS")
                assert_foreign_same(before_config, before_ipfw)
            finally:
                for p in pending:
                    if p.poll() is None:
                        p.terminate()
                        try:
                            p.communicate(timeout=2)
                        except subprocess.TimeoutExpired:
                            p.kill()
                            p.communicate(timeout=2)
        finally:
            if holder.poll() is None:
                holder.terminate()
                try:
                    holder.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    holder.kill()
                    holder.wait(timeout=2)
    assert_foreign_same(before_config, before_ipfw)
    result = {
        "help_rc0_before_fd9_including_busy": helps,
        "invalid_rc64_before_fd9_including_busy": invalid,
        "unknown_verb_refused": True,
        "status_invalid_options_rejected_before_fd9": len(status_invalid),
        "s05a_status_json_verified_stopped_even_with_busy_fd9": True,
        "private_real_fd9_busy_rejects_valid_mutators_rc75": len(blocked),
        "config_ipfw_engine_unchanged": True,
        "native_gui_locale_clicks_not_claimed": True,
        "no_mutating_verb_reached_dispatch": True,
    }
    print("S03E_NATIVE_CURRENT_PUBLIC_CLI=" + json.dumps(result, sort_keys=True))
    print("S03E_ACTUAL_HELP_INVALID_AND_FD9_BUSY_CONTRACT=PASS")
    print("S03E_S05A_JSON_IMPLEMENTED=1")
    print("S03E_FORCE_SUCCESS_NOT_CLAIMED=1")
    return result


def main() -> None:
    source_routes()
    if sys.argv[1:] == ["--source-routes"]:
        print("S03E_SOURCE_ROUTE_ONLY_PASS")
        return
    if sys.argv[1:] == ["--early-cli"]:
        portable_early_cli()
        return
    if sys.argv[1:] != ["--native"]:
        raise Refusal("S03E_USAGE_SOURCE_ROUTES_OR_NATIVE")
    native_cli()


if __name__ == "__main__":
    try:
        main()
    except (Refusal, OSError, ValueError, subprocess.TimeoutExpired) as ex:
        reason = str(ex)
        if not reason.startswith("S03E_"):
            reason = type(ex).__name__
        print("S03E_FAIL=" + reason[:230], file=sys.stderr)
        raise SystemExit(1)
