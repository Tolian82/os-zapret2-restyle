#!/usr/bin/env python3
"""Disposable OPNsense G06: zero ordinary profiles and Voice-only shared FD9.

Runs after G04 genuine v1.0.7 first-install and saved-empty same-archive
reinstall. Only installed HTTPS Apply/configctl may change Config/runtime.
No direct IPFW, separate engine, WAN traffic or synthetic Config writer.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

from stage2_source_revision import revision_from_makefile, version_from_file

ROOT = Path(__file__).resolve().parent
CONFIG = Path("/conf/config.xml")
ENGINE = Path("/usr/local/etc/zapret2/binaries/my/dvtws2")
ACTIVE = Path("/usr/local/etc/zapret2/runtime-v2")
PID = Path("/var/run/dvtws2.pid")
JOURNAL = Path("/var/db/zapret2/shared-apply/operation.json")
SERVICE = Path("/usr/local/opnsense/scripts/OPNsense/Zapret/zapret_service.sh")
ORDINARY = ("--filter-tcp=65431\n--filter-l7=http\n--blob=http_iana_org\n"
            "--payload=http_req\n--lua-desync=fake:blob=http_iana_org:tcp_md5")
VOICE_ARGS = ("--filter-udp=3478\n--filter-l7=stun\n--payload=stun\n"
              "--lua-desync=fake:blob=0x00000000000000000000000000000000:repeats=2")
TARGET = "192.0.2.42/32"
SERVICES = ("telegram", "discord", "x", "sip", "custom")
OWNED = re.compile(r"^190[0-9]{2}\s")
LAB = re.compile(r"^191(?:[0-2][0-9]|3[01])\s")


class Refusal(RuntimeError):
    pass


def need(ok, message):
    if not ok:
        raise Refusal(message)


def run(*argv, timeout=30):
    return subprocess.run(list(argv), check=False, timeout=timeout,
                          capture_output=True, text=True)


def output(*argv, timeout=30):
    result = run(*argv, timeout=timeout)
    need(result.returncode == 0, "G06_ACTION_REFUSED:" +
         Path(argv[0]).name + ":rc=" + str(result.returncode))
    return result.stdout


def module(filename):
    spec = importlib.util.spec_from_file_location(
        "g06_" + filename.replace(".", "_").replace("-", "_"), ROOT / filename)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def rule_sets():
    listing = output("/sbin/ipfw", "-q", "list", timeout=15).splitlines()
    return ([row for row in listing if OWNED.match(row)],
            [row for row in listing if not OWNED.match(row)])


def prestart_rule_sets():
    """Read-only cold observation: an absent kernel is not an empty loaded one."""
    listing = run("/usr/bin/env", "LC_ALL=C", "/sbin/ipfw", "-q", "list", timeout=15)
    fw = run("/sbin/kldstat", "-q", "-m", "ipfw").returncode
    divert = run("/sbin/kldstat", "-q", "-m", "ipdivert").returncode
    return classify_prestart_rules(listing.returncode, listing.stdout, listing.stderr,
                                   fw, divert)


def classify_prestart_rules(rc, stdout, stderr, fw, divert):
    if (rc, fw, divert) == (71, 1, 1) and "Protocol not available" in stderr:
        return None
    need((rc, fw, divert) == (0, 0, 0), "G06_PRESTART_IPFW_UNQUALIFIED")
    rows = stdout.splitlines()
    for row in rows:
        number = row.split(None, 1)[0] if row.strip() else ""
        need(number.isdecimal() and not 19000 <= int(number) <= 19131,
             "G06_PRESTART_OWNED_OR_UNKNOWN_RULE")
    return ([], rows)


def cold_default_rules(rows):
    # Match the existing production firewall_cold_load_ipfw grammar:
    # exactly one default allow and only the FreeBSD orphan-state counters.
    # No extra default-deny, 65534 or arbitrary foreign rule is accepted.
    return (rows.count("65535 allow ip from any to any") == 1 and
            all(row == "65535 allow ip from any to any" or
                re.match(r"^65535 count ip from any to any not(?: |$)", row)
                for row in rows))


def first_foreign_rules(before):
    current, foreign = rule_sets()
    need(not current and not any(LAB.match(row) for row in foreign),
         "G06_FIRST_EMPTY_APPLY_HAS_OWNED_RULE")
    if before is None:
        # The real Apply, not the test, may initialize a previously absent
        # kernel. No extra foreign rules may appear on that cold transition.
        accept = run("/sbin/sysctl", "-n", "net.inet.ip.fw.default_to_accept")
        print("G06_COLD_IPFW_BASELINE=" + json.dumps({
            "rule_count": len(foreign),
            "default_allow_count": foreign.count("65535 allow ip from any to any"),
            "orphan_counter_count": sum(bool(re.match(
                r"^65535 count ip from any to any not(?: |$)", row)) for row in foreign),
            "default_accept": accept.returncode == 0 and accept.stdout.strip() == "1",
        }), flush=True)
        need(accept.returncode == 0 and accept.stdout.strip() == "1" and
             cold_default_rules(foreign), "G06_COLD_IPFW_FOREIGN_RULE_CHANGED")
    else:
        need((current, foreign) == before, "G06_FIRST_FOREIGN_RULE_CHANGED")
    return foreign


def check_rules(rows, voice, ordinary):
    need(len(rows) == int(voice) + int(ordinary), "G06_OWNED_RULE_COUNT_MISMATCH")
    if voice:
        need(rows[0].startswith("19000 divert 989 udp ") and
             "to table(zapret2_voice_telegram)" in rows[0] and
             "out not diverted not sockarg xmit lo0" in rows[0],
             "G06_VOICE_RULE_NOT_DESTINATION_SCOPED")
    if ordinary:
        nr = 19001 if voice else 19000
        need(rows[-1].startswith(str(nr) + " divert 989 tcp ") and
             "to any 65431 " in rows[-1] and
             "out not diverted not sockarg xmit lo0" in rows[-1],
             "G06_ORDINARY_RULE_NOT_PORT_SCOPED")
    need(not any("udp from any to any" in row for row in rows),
         "G06_WILDCARD_ORDINARY_UDP_INTERCEPT")


def fast():
    need(re.fullmatch(r"job\.[A-Za-z0-9]{4,40}", "job.jUGcJp") is not None,
         "G11_JOB_ID_REGEX_REJECTED_REAL_NATIVE_JOB")
    voice = ("19000 divert 989 udp from any to table(zapret2_voice_telegram) "
             "out not diverted not sockarg xmit lo0")
    ordinary = ("19001 divert 989 tcp from any to any 65431 "
                "out not diverted not sockarg xmit lo0")
    for rows, a, b in (([], 0, 0), ([voice], 1, 0), ([voice, ordinary], 1, 1)):
        check_rules(rows, a, b)
    for rows, a, b in (([ordinary], 0, 1), ([voice, voice], 1, 0),
                       ([voice.replace("table(zapret2_voice_telegram)", "any")], 1, 0),
                       ([voice.replace("lo0", "vtnet1")], 1, 0)):
        try:
            check_rules(rows, a, b)
        except Refusal:
            continue
        raise AssertionError("G06_SCOPED_IPFW_NEGATIVE_ACCEPTED")
    need(classify_prestart_rules(71, "", "Protocol not available", 1, 1) is None,
         "G06_COLD_ABSENT_KERNEL_NOT_RECOGNIZED")
    need(classify_prestart_rules(0, "65535 allow ip from any to any", "", 0, 0) ==
         ([], ["65535 allow ip from any to any"]), "G06_LOADED_BASELINE_NOT_RECOGNIZED")
    for args in ((71, "", "Protocol not available", 0, 1),
                 (71, "", "other", 1, 1),
                 (0, "19099 allow ip from any to any", "", 0, 0),
                 (0, "19131 allow ip from any to any", "", 0, 0)):
        try:
            classify_prestart_rules(*args)
        except Refusal:
            continue
        raise AssertionError("G06_PRESTART_NEGATIVE_ACCEPTED")
    default = "65535 allow ip from any to any"
    counter = "65535 count ip from any to any not orphaned"
    for rows in ([default], [counter, default], [default, counter]):
        need(cold_default_rules(rows), "G06_VALID_COLD_DEFAULT_REFUSED")
    for rows in ([], [counter], [default, default], [default, "65535 deny ip from any to any"],
                 [default, "65534 allow ip from any to any"], [default, "100 allow ip from any to any"],
                 [default, "65535 count ip from any to any nothing"]):
        need(not cold_default_rules(rows), "G06_UNSAFE_COLD_DEFAULT_ACCEPTED")
    class FormCapture:
        def __init__(self):
            self.forms = []
        def api(self, method, path, form=None):
            if method == "GET":
                return {"zapret": {"hostlist": {"telegramips": ""}}}
            self.forms.append(dict(form))
            return {"result": "saved", "status": "ok", "applied": True}
    fake = FormCapture()
    strategies(fake, "", first=True, target_mode="all")
    strategies(fake, ORDINARY)
    need(fake.forms[0].get("zapret[hostlist][mode]") == "all" and
         "zapret[hostlist][mode]" not in fake.forms[1],
         "G06_EXPLICIT_TARGET_MODE_FIXTURE_NOT_SCOPED")
    for first, mode in ((False, "all"), (True, "list"), (True, "auto")):
        try:
            strategies(fake, "", first=first, target_mode=mode)
        except Refusal:
            continue
        raise AssertionError("G06_INVALID_FIXTURE_TARGET_MODE_ACCEPTED")
    need(len(fake.forms) == 2, "G06_INVALID_FIXTURE_MODE_POSTED")
    events = []
    class GuardedForm(FormCapture):
        def api(self, method, path, form=None):
            if method == "POST":
                events.append("post")
            return super().api(method, path, form)
    guarded = GuardedForm()
    strategies(guarded, ORDINARY, before_submit=lambda: events.append("idle"))
    need(events == ["idle", "post"] and len(guarded.forms) == 1,
         "G06_GUARD_NOT_BEFORE_SINGLE_POST")
    def refused_guard():
        events.append("refused")
        raise Refusal("G06_TEST_FD9_REFUSED")
    try:
        strategies(guarded, ORDINARY, before_submit=refused_guard)
    except Refusal:
        pass
    else:
        raise AssertionError("G06_REFUSED_GUARD_ACCEPTED")
    need(events == ["idle", "post", "refused"] and len(guarded.forms) == 1,
         "G06_REFUSED_GUARD_POSTED")
    need(voice_refusal_codes(b"syslog S13_VOICE_APPLY_TRACE=detached-gate-refused\n"
          b"S13_RUNNING_APPLY_REFUSAL=S13_RUNNING_HANDOFF_PH01\n"
          b"S13_RUNNING_APPLY_REFUSAL=S10_SEMANTIC_PREPARED_REFUSED\n"
          b"S13_RUNNING_APPLY_REFUSAL=S13_LIST_PRECHECK_SOURCE_DRIFT\n"
          b"S13_RUNNING_APPLY_REFUSAL=S13_LIST_PRECHECK_SOURCE_DRIFT_PRIVATE\n"
          b"S13_VOICE_APPLY_TRACE=source-refused-private\n"
          b"S13_RUNNING_APPLY_REFUSAL=PRIVATE_USER_DATA\n"
          b"S13_VOICE_DETACHED_REFUSAL=php-model-validation\n"
          b"S13_VOICE_DETACHED_REFUSAL=php-model-validation-private\n"
          b"S13_VOICE_DETACHED_REFUSAL=receipt-mismatch") ==
          ["detached-gate-refused","S13_RUNNING_HANDOFF_PH01",
           "S10_SEMANTIC_PREPARED_REFUSED","S13_LIST_PRECHECK_SOURCE_DRIFT",
           "php-model-validation","receipt-mismatch"],
         "G06_REFUSAL_DIAGNOSTIC_VOCABULARY")
    # Exercise the actual builder, including split files and omitted fields.
    from email.parser import BytesParser
    from email.policy import default
    boundary = "zapret-test-boundary-5b3e4c"
    blob = domain_fixture(25000).encode()
    body = multipart_wire([("zapret[strategy][trafficargs]", ORDINARY)],
                          {"userdomains": blob}, boundary)
    message = BytesParser(policy=default).parsebytes(
        ("Content-Type: multipart/form-data; boundary=" + boundary + "\r\n\r\n").encode() + body)
    parts = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True)
             for p in message.iter_parts()}
    need(json.loads(parts["list_upload_manifest"]) == [{"field": "userdomains", "parts": 3}] and
         b"".join(parts[f"list_userdomains_{index}"] for index in range(3)) == blob,
         "S14_TEST_MULTIPART_ROUNDTRIP")
    doc = {"snapshot": "a" * 64, "zapret": {
        "voice": {name: {"enabled": "0", "args": ""} for name in SERVICES},
        "hostlist": {name + "ips": ("192.0.2.42\n" if name == "telegram" else "")
                     for name in SERVICES}}}
    fields, uploads = voice_wire(doc, True, "apply", omit=True, replacement=ipset_fixture(0x5a5a))
    manifest = json.loads(dict(fields)["voice_form_manifest"])
    need(manifest["unchanged_lists"] == ["telegramips", "xips", "sipips", "customips"] and
         set(uploads) == {"discordips"} and all("[hostlist]" not in key for key, _ in fields),
         "S14_TEST_VOICE_UNCHANGED_WIRE")
    # Exercise the already-qualified cache seeder in a disposable local
    # directory; no installed paths or production release selection touched.
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from unittest.mock import patch
    cache = module("stage5-native-protected-update.py")
    upstream = SimpleNamespace(RELEASE="v1.0.7")
    env = {"GITHUB_ACTIONS": "true", **{key: "1" for key in (
        "ZAPRET2_G06_SHARED_NATIVE", "ZAPRET2_G04_DISPOSABLE_NATIVE",
        "ZAPRET2_G04_RUNTIME_NATIVE", "ZAPRET2_STAGE2_REAL_CLEAN_INSTALL",
        "ZAPRET2_NATIVE_BUILD_CI")}}
    class LocalCachePath(type(Path())):
        def lstat(self):
            info = super().lstat()
            # Simulate root ownership only in this temporary source test,
            # including on the non-root Ubuntu runner. Mode remains real.
            return SimpleNamespace(st_mode=info.st_mode, st_uid=0)

    with TemporaryDirectory() as temp:
        base = LocalCachePath(temp) / "state"
        with patch.object(cache, "Path", return_value=base), \
             patch.object(cache.os, "geteuid", return_value=0), \
             patch.object(cache.os, "uname", return_value=SimpleNamespace(sysname="FreeBSD")), \
             patch.dict(cache.os.environ, env, clear=True):
            for key in env:
                with patch.dict(cache.os.environ, {key: "0"}):
                    try:
                        cache.seed_qualified_stable_tag_for_disposable_guest(upstream, g06_shared=True)
                    except RuntimeError as error:
                        need(str(error) == "NATIVE_STABLE_RELEASE_CACHE_NOT_QUALIFIED" and
                             not base.exists(), "G06_STABLE_CACHE_REFUSAL_CHANGED_STATE")
                    else:
                        raise AssertionError("G06_STABLE_CACHE_UNSCOPED_ADMISSION")
            cache.seed_qualified_stable_tag_for_disposable_guest(upstream, g06_shared=True)
            need((base / "releases.cache").read_bytes() == b"v1.0.7\n",
                 "G06_STABLE_CACHE_EXACT_TAG_REQUIRED")
            try:
                cache.seed_qualified_stable_tag_for_disposable_guest(upstream, g06_shared=True)
            except RuntimeError as error:
                need(str(error) == "NATIVE_STABLE_RELEASE_CACHE_PREEXISTS",
                     "G06_STABLE_CACHE_UNEXPECTED_REPLAY_REFUSAL")
            else:
                raise AssertionError("G06_STABLE_CACHE_REPLAY_ACCEPTED")
    # The actual HTTPS API adapter must keep login cookies, CSRF, POST bytes
    # and a strict response cap; never accept an HTTP/1.1 fallback or replay.
    import http.cookiejar
    jar = http.cookiejar.CookieJar()
    jar.set_cookie(http.cookiejar.Cookie(0, "session", "fixture", None, False,
        "127.0.0.1", False, False, "/", True, True, None, True, None, None, {}))
    client = BrowserProtocolApi(urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar)))
    response_bytes = json.dumps({"large": ipset_fixture(0x5a5a)}).encode()
    req = urllib.request.Request(client.ORIGIN + "/api/zapret/voice/validate",
        data=b"exact-multipart-bytes", method="POST",
        headers={"X-CSRFToken": "fixture", "Content-Type": "multipart/form-data; boundary=fixture"})
    def fake_curl(argv, **kwargs):
        need(argv[0] == client.CURL and "--http2" in argv and "--location" not in argv and
             kwargs["input"] == b"exact-multipart-bytes", "S14_HTTP2_TEST_REQUEST_CHANGED")
        header = Path(argv[argv.index("--header") + 1][1:]).read_text().lower()
        need("cookie: session=fixture" in header and "x-csrftoken: fixture" in header and
             "content-type: multipart/form-data; boundary=fixture" in header,
             "S14_HTTP2_TEST_AUTH_OR_MEDIA_LOST")
        Path(argv[argv.index("--dump-header") + 1]).write_bytes(b"HTTP/2 200\r\ncontent-type: application/json\r\n\r\n")
        Path(argv[argv.index("--output") + 1]).write_bytes(response_bytes)
        return SimpleNamespace(returncode=0, stdout=b"200 2")
    with patch.object(subprocess, "run", side_effect=fake_curl) as executed:
        with client.open(req, timeout=30) as reply:
            need(reply.read() == response_bytes, "S14_HTTP2_TEST_RESPONSE_CHANGED")
        need(executed.call_count == 1, "S14_HTTP2_TEST_REPLAY")
    with patch.object(subprocess, "run", return_value=SimpleNamespace(
            returncode=0, stdout=b"200 1.1")) as executed:
        try:
            client.open(req, timeout=30)
        except Refusal as error:
            need(str(error) == "S14_HTTP2_PROTOCOL_OR_STATUS_REFUSED" and executed.call_count == 1,
                 "S14_HTTP2_TEST_FALLBACK_REPLAY")
        else:
            raise AssertionError("S14_HTTP2_TEST_FALLBACK_ACCEPTED")
    print("S14_HTTP2_CLIENT_SOURCE=PASS")
    print("S14_G06_STABLE_CACHE_SCOPE=PASS")
    print("S14_MULTIPART_NATIVE_CLIENT_SOURCE=PASS")
    print("G06_NATIVE_SHARED_FAST=PASS")


def owner(page):
    need(JOURNAL.is_file() and not JOURNAL.is_symlink(),
         "G06_SHARED_JOURNAL_MISSING")
    st = JOURNAL.stat()
    need(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and
         st.st_mode & 0o077 == 0 and st.st_size < 8192,
         "G06_SHARED_FD9_JOURNAL_NOT_TRUSTED")
    data = json.loads(JOURNAL.read_text())
    detail = data.get("detail")
    need(data.get("schema") == 1 and data.get("phase") == "committed" and
         isinstance(detail, dict) and detail.get("page") == page and
         re.fullmatch(r"[a-f0-9]{32}", str(detail.get("id", ""))),
         "G06_SHARED_FD9_COMMIT_MISSING")
    return detail["id"]


def running(engine_sha, foreign_before, voice, ordinary, page):
    need(hashlib.sha256(ENGINE.read_bytes()).hexdigest() == engine_sha,
         "G06_DVTWS2_BINARY_CHANGED")
    status = run(str(SERVICE), "status")
    need(status.returncode == 0 and "zapret is running" in status.stdout,
         "G06_ENGINE_NOT_RUNNING")
    value = PID.read_text().strip()
    need(value.isdigit() and int(value) > 1 and not PID.is_symlink(),
         "G06_REAL_ENGINE_PID_INVALID")
    census = output("/bin/ps", "-ax", "-o", "pid=", "-o", "command=")
    real = [int(row.strip().split(None, 1)[0])
            for row in census.splitlines()
            if len(row.strip().split(None, 1)) == 2 and
            row.strip().split(None, 1)[0].isdigit() and
            (row.strip().split(None, 1)[1] == str(ENGINE) or
             row.strip().split(None, 1)[1].startswith(str(ENGINE) + " "))]
    need(real == [int(value)], "G06_MULTIPLE_OR_FOREIGN_DVTWS2")
    rules, foreign = rule_sets()
    need(foreign == foreign_before, "G06_FOREIGN_IPFW_CHANGED")
    check_rules(rules, voice, ordinary)
    traffic = (ACTIVE / "traffic-user.conf").read_bytes()
    ordinary_text = traffic.decode("utf-8")
    if ordinary:
        # Blob resolver rewrites the user source to native absolute blob
        # references; compare semantics here, saved raw Config separately.
        need("--filter-tcp=65431" in ordinary_text and
             "--payload=http_req" in ordinary_text and
             "--lua-desync=fake:blob=http_iana_org:tcp_md5" in ordinary_text,
             "G06_RESOLVED_ORDINARY_PROFILE_MISSING")
    else:
        need(not ordinary_text.strip(), "G06_GHOST_ORDINARY_PROFILE")
    need((ACTIVE / "tcp-ports.txt").read_text().strip() ==
         ("65431" if ordinary else "") and
         not (ACTIVE / "udp-ports.txt").read_text().strip(),
         "G06_ZERO_ORDINARY_PORT_ARTIFACTS_INCONSISTENT")
    plan = json.loads((ACTIVE / "voice-plan.json").read_text())
    need(plan.get("schema") == 1 and
         plan.get("source", {}).get("ordinary_sha256") ==
         hashlib.sha256(traffic).hexdigest() and
         len(plan.get("profiles", [])) == int(voice),
         "G06_SHARED_RELEASE_ORDINARY_SHA_NOT_BOUND")
    tokens = (ACTIVE / "traffic.conf").read_text().split()
    need(tokens.count("--name=voice-telegram") == int(voice) and
         tokens.count("--new") == int(bool(voice and ordinary)) and
         bool(tokens) == bool(voice or ordinary),
         "G06_FABRICATED_EMPTY_ORDINARY_OR_MISSING_VOICE")
    if voice:
        table = output("/sbin/ipfw", "table", "zapret2_voice_telegram", "list")
        need("192.0.2.42" in table, "G06_VOICE_DESTINATION_TABLE_MISSING")
    cfg = ET.fromstring(CONFIG.read_bytes()).find("./OPNsense/Zapret")
    need(cfg is not None and cfg.findtext("general/enabled") == "1" and
         cfg.findtext("general/waninterface") == "lo0" and
         (cfg.findtext("strategy/trafficargs") or "") ==
         (ORDINARY if ordinary else "") and
         (cfg.findtext("hostlist/youtubedomains") or "") == "" and
         cfg.findtext("voice/telegram/enabled") == ("1" if voice else "0"),
         "G06_NATIVE_CONFIG_NOT_SAVED_AS_REQUESTED")
    return {"pid": int(value), "id": owner(page), "rules": rules}


def await_strategy_apply_idle():
    """Use the already qualified G03 guard before one independent POST.

    This is test-only admission, not a bypass, retry or substitute for the
    controller guard. The original Config/WAL and process births must stay
    identical throughout the bounded lifecycle-lock observation.
    """
    g03 = module("stage2-opnsense-g03-first-install.py")
    monitor = Path("/var/run/zapret2-supervisor-monitor.pid")

    def snapshot():
        config = CONFIG.read_bytes()
        journal = None
        if os.path.lexists(JOURNAL):
            info = JOURNAL.lstat()
            need(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and
                 info.st_size <= 8192, "G06_GUARD_WAL_UNQUALIFIED")
            journal = JOURNAL.read_bytes()
            need(json.loads(journal).get("phase") in ("committed", "restored"),
                 "G06_GUARD_WAL_NONTERMINAL")
        processes = []
        for path in (PID, monitor):
            if not os.path.lexists(path):
                processes.append(None)
                continue
            info = path.lstat()
            need(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and
                 info.st_size <= 64, "G06_GUARD_PID_UNQUALIFIED")
            raw = path.read_bytes()
            ident = raw.decode("ascii").strip()
            need(re.fullmatch(r"[1-9][0-9]*", ident) is not None,
                 "G06_GUARD_PID_INVALID")
            observed = run("/bin/ps", "-p", ident, "-o", "lstart=", "-o", "command=", timeout=15)
            need(observed.returncode == 0 and bool(observed.stdout.strip()),
                 "G06_GUARD_PROCESS_MISSING")
            processes.append((raw, info.st_dev, info.st_ino, info.st_mtime_ns,
                              info.st_ctime_ns, observed.stdout))
        need((processes[0] is None) == (processes[1] is None),
             "G06_GUARD_PARTIAL_PROCESS_PAIR")
        return config, journal, tuple(processes)

    def guard():
        return run("/usr/local/sbin/configctl", "zapret", "strategy_lab_guard", timeout=15)

    baseline = snapshot()
    g03.await_original_fd9_idle(guard, snapshot, baseline,
                                label="G06_BEFORE_STRATEGIES", sleep=time.sleep)
    print("G06_BEFORE_STRATEGIES_FD9_IDLE=PASS", flush=True)


def strategies(web, text, first=False, *, target_mode=None, transport=False, before_submit=None):
    need(target_mode is None or (first and target_mode == "all"),
         "G06_FIXTURE_TARGET_MODE_SCOPE")
    node = web.api("GET", "/api/zapret/settings/get").get("zapret")
    need(isinstance(node, dict) and
         isinstance(node.get("hostlist", {}).get("telegramips"), str),
         "G06_FRESH_STRATEGIES_BASELINE_UNAVAILABLE")
    form = [("zapret[sync][telegramips_baseline]",
             node["hostlist"]["telegramips"]),
            ("zapret[strategy][trafficargs]", text)]
    if first:
        form.extend([("zapret[general][enabled]", "1"),
                     ("zapret[general][waninterface]", "lo0")])
        if target_mode is not None:
            form.append(("zapret[hostlist][mode]", target_mode))
    if transport:
        reply = transport_strategies_apply(web, form, before_submit=before_submit)
    else:
        if before_submit is not None:
            before_submit()
        reply = web.api("POST", "/api/zapret/settings/apply", form)
    if not (reply.get("result") == "saved" and reply.get("status") == "ok" and
            reply.get("applied") is True):
        reason = reply.get("reason")
        print("G06_STRATEGIES_APPLY_REFUSAL=" + json.dumps({
            "result": reply.get("result") if reply.get("result") in ("saved", "failed") else "unknown",
            "reason": reason if isinstance(reason, str) and
                      re.fullmatch(r"[a-z0-9-]{1,100}", reason) else "unspecified",
            "requires_review": reply.get("requires_review") is True,
            "applied": reply.get("applied") is True,
        }), flush=True)
        stage = Path("/var/run/zapret2-execution.status")
        if stage.is_file() and not stage.is_symlink() and stage.stat().st_size <= 4096:
            parts = stage.read_text(errors="replace").strip().split("|", 5)
            if len(parts) == 6:
                name, state, reason = parts[2], parts[3], parts[5]
                print("G06_RUNTIME_BUILD_STAGE=" + json.dumps({
                    "index": parts[0] if re.fullmatch(r"[0-9]{1,2}", parts[0]) else "unknown",
                    "stage": name if re.fullmatch(r"[a-z0-9-]{1,40}", name) else "unknown",
                    "state": state if state in ("ok", "failed", "running", "stopped") else "unknown",
                    "reason": reason if re.fullmatch(r"[A-Z0-9_]{1,64}", reason) else "redacted",
                }), flush=True)
        raise Refusal("G06_STRATEGIES_HTTPS_APPLY_NOT_COMMITTED")


def voice_form(document, enabled):
    node, snap = document.get("zapret"), document.get("snapshot")
    need(isinstance(node, dict) and isinstance(snap, str) and
         re.fullmatch(r"[a-f0-9]{64}", snap) and
         isinstance(node.get("voice"), dict) and
         isinstance(node.get("hostlist"), dict),
         "G06_VOICE_MODEL_SNAPSHOT_INVALID")
    fields = [("zapret[sync][snapshot]", snap)]
    for name in SERVICES:
        row = node["voice"].get(name)
        need(isinstance(row, dict) and str(row.get("enabled")) in ("0", "1"),
             "G06_VOICE_SERVICE_MODEL_INCOMPLETE")
        state = ("1" if enabled else "0") if name == "telegram" else str(row["enabled"])
        need(name == "telegram" or state == "0", "G06_FOREIGN_VOICE_SERVICE_ENABLED")
        fields.extend([("zapret[voice][" + name + "][enabled]", state),
                       ("zapret[voice][" + name + "][args]",
                        VOICE_ARGS if name == "telegram" else str(row.get("args", ""))),
                       ("zapret[hostlist][" + name + "ips]",
                        TARGET if name == "telegram"
                        else str(node["hostlist"].get(name + "ips", "")))])
    need(len(fields) == 16, "G06_EXPECTED_FIVE_NATIVE_VOICE_SERVICES")
    return fields


def require_all_target_mode():
    need(ET.fromstring(CONFIG.read_bytes()).findtext(
         "./OPNsense/Zapret/hostlist/mode") == "all",
         "G06_EXPLICIT_ALL_FIXTURE_MODE_NOT_SAVED")


# A failed public request must retain its real phase/cause, not raw system
# logs, Config, command lines or user content. Read at most 512 KiB per
# existing root-owned log; compare file identity to exclude pre-request bytes.
VOICE_LOGS = tuple(Path(p) for p in ("/var/log/system/latest.log",
    "/var/log/configd/latest.log", "/var/log/system.log", "/var/log/configd.log"))
VOICE_TRACE = re.compile(rb"(?<![A-Za-z0-9_])S13_VOICE_APPLY_TRACE=(stage-refused|stage-recheck-refused|php-stage-refused|detached-gate-refused|prepare-refused|build-refused|source-refused|source-receipt-refused)(?![A-Za-z0-9_-])")
VOICE_SOURCE = re.compile(rb"(?<![A-Za-z0-9_])S13_RUNNING_APPLY_REFUSAL=(S13_RUNNING_HANDOFF_(?:UNKNOWN|PH0[1-3]|PY0[1-6]|SH(?:0[1-3]|1[4-9]|20)|(?:PL|GL|WL|NL|RL|FL|EL|BL)L[1-9][0-9]{0,4}|OWNER_CHANGED|QUEUE_REQUIRED|IDLE_CHANGED)|S13_LIST_PRECHECK_(?:OWNER|CONFIG|ENGINE|SOURCE_DRIFT|SOURCE|PRIOR|SEAL|CHOICE|WAN|PROCESS|RECHECK)|S10_PREPARED_DISPATCH_(?:OWNER_REQUIRED|BIND_CHANGED|WITNESS_CHANGED)|S10_SEMANTIC_PREPARED_REFUSED|S10_MANAGED_HANDOFF_SCOPE_REQUIRED|S13_RUNNING_PUBLIC_(?:CHOICE_CHANGED|IDLE_CHANGED|OUTCOME_UNCERTAIN)|S13_RUNNING_VOICE_(?:RESTART_REQUIRED|OUTCOME_UNCERTAIN)|S13_LIST_APPLY_(?:OUTCOME_UNCERTAIN|RUNNING_UNVERIFIED|PROCESS_CHANGED|REFUSED_OR_UNCERTAIN)|UNCLASSIFIED_PARITY_REFUSAL)(?![A-Za-z0-9_])")


VOICE_DETACHED = re.compile(rb"(?<![A-Za-z0-9_])S13_VOICE_DETACHED_REFUSAL=(native-probe-unavailable|php-ipset-normalization|prepare-owner-changed|php-ipset-unavailable|php-child-unavailable|voice-workspace-race|native-probe-refused|php-incomplete-field|php-model-validation|php-ipset-validation|php-unchanged-field|predecessor-before|predecessor-after|php-foreign-field|php-changed-field|php-ipset-receipt|php-child-refused|php-child-timeout|voice-plan-scope|receipt-mismatch|php-enabled-mode|workspace-shape|workspace-race|workspace-path|workspace-size|start-firewall|php-stale-base|php-model-leaf|php-plan-shape|owner-residue|owner-running|owner-changed|prepare-owner|prepare-scope|start-release|start-runtime|php-plan-file|php-plan-page|receipt-json|start-config|start-engine|unclassified|owner-scope|mode-option|found-write|start-owner|start-epoch|prepare-fd|plan-scope|plan-delta|start-wan|owner-fd)(?![A-Za-z0-9_-])")


def voice_refusal_codes(raw):
    return [match.group(1).decode("ascii") for pattern in (VOICE_TRACE, VOICE_SOURCE, VOICE_DETACHED)
            for match in pattern.finditer(raw)][-32:]


def voice_log_cursor():
    cursors = {}
    for path in VOICE_LOGS:
        try:
            info = path.stat()
            if stat.S_ISREG(info.st_mode) and info.st_uid == 0:
                cursors[path] = (info.st_dev, info.st_ino, info.st_size)
        except OSError:
            pass
    return cursors


def voice_failure_image():
    image = {}
    for key, path, limit in (("journal", JOURNAL, 65536), ("config", CONFIG, 16*1024*1024),
                             ("pid", PID, 64)):
        try:
            # Native Config is a fixed system path and can be a symlink
            # or owned by the web service. Observe the actual regular target,
            # as G06 already does, without granting any new write authority.
            info = path.stat() if key == "config" else path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_size > limit or
                    (key != "config" and info.st_uid != 0)):
                continue
            with path.open("rb") as stream:
                current = os.fstat(stream.fileno())
                if (current.st_dev,current.st_ino) != (info.st_dev,info.st_ino):
                    continue
                raw = stream.read(limit+1)
                final = os.fstat(stream.fileno())
                if (final.st_size,final.st_mtime_ns) != (current.st_size,current.st_mtime_ns):
                    continue
            if len(raw) > limit:
                continue
            image[key] = json.loads(raw) if key == "journal" else hashlib.sha256(raw).digest()
        except (OSError, ValueError, UnicodeError):
            pass
    return image


def voice_failure_report(before, cursors):
    after = voice_failure_image()
    journal = after.get("journal")
    journal = journal if isinstance(journal, dict) else {}
    detail = journal.get("detail")
    detail = detail if isinstance(detail, dict) else {}
    phase = journal.get("phase")
    pin = journal.get("manifest")
    codes, reads = [], 0
    for path in VOICE_LOGS:
        try:
            with path.open("rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != 0:
                    continue
                old = cursors.get(path)
                offset = max(0,info.st_size-524288)
                if old is not None and old[:2] == (info.st_dev,info.st_ino) and old[2] <= info.st_size:
                    offset = max(offset,old[2])
                stream.seek(offset)
                codes.extend(voice_refusal_codes(stream.read(524288)))
            reads += 1
        except OSError:
            continue
    return {"phase": phase if phase in ("prepared","activating","activated","config-saved",
                    "committed","restored") else "unknown",
            "page": detail.get("page") if detail.get("page") in ("voice","strategies") else "unknown",
            "pin_schema": pin.get("schema") if isinstance(pin,dict) and pin.get("schema") in (1,2) else None,
            "running_predecessor": "running_predecessor" in journal,
            **{key+"_unchanged": before[key] == after[key] if key in before and key in after else None
               for key in ("journal","config","pid")},
            "refusal_log_reads": reads, "refusal_codes": list(dict.fromkeys(codes))[-32:]}


# Test-only HTTP client. Match the real browser wire, not a second Config
# writer or an out-of-band upload. All data is documentation-only fixture data.
PART_BYTES = 1048576


def multipart_wire(fields, uploads, boundary):
    fields = list(fields)
    files = []
    manifest = []
    for field, raw in uploads.items():
        need(re.fullmatch(r"[a-z]+", field) and isinstance(raw, bytes) and
             4096 <= len(raw) <= 4 * PART_BYTES, "S14_TEST_UPLOAD_SCOPE")
        count = (len(raw) + PART_BYTES - 1) // PART_BYTES
        manifest.append(field if count == 1 else {"field": field, "parts": count})
        for index in range(count):
            name = "list_" + field + ("" if count == 1 else "_" + str(index))
            files.append((name, raw[index * PART_BYTES:(index + 1) * PART_BYTES]))
    if manifest:
        fields.append(("list_upload_manifest", json.dumps(manifest, separators=(",", ":"))))
    names = [name for name, _ in fields + files]
    need(len(names) == len(set(names)) and all(re.fullmatch(r"[a-zA-Z0-9_\[\]]+", n) for n in names),
         "S14_TEST_MULTIPART_DUPLICATE_OR_NAME")
    chunks = []
    for name, value in fields + files:
        header = f'Content-Disposition: form-data; name="{name}"'
        if isinstance(value, bytes):
            header += f'; filename="{name}.txt"\r\nContent-Type: text/plain'
        else:
            value = value.encode("utf-8")
        need(boundary.encode() not in value, "S14_TEST_BOUNDARY_COLLISION")
        chunks.extend([("--" + boundary).encode(), header.encode(), b"", value])
    chunks.extend([("--" + boundary + "--").encode(), b""])
    return b"\r\n".join(chunks)


class BrowserProtocolApi:
    """Disposable HTTPS API client: require HTTP/2 as normal browsers use.

    OPNsense 26.7 core#10543 reports corrupted HTTP/1.1 chunked replies.
    Keep the real login cookie/CSRF and exact API bytes; no server changes,
    response repair, protocol fallback, redirect or mutating-request replay.
    """
    ORIGIN = "https://127.0.0.1"
    CURL = "/usr/local/bin/curl"
    MAX = 2 * PART_BYTES

    def __init__(self, opener):
        import http.cookiejar
        jars = [handler.cookiejar for handler in opener.handlers
                if isinstance(handler, urllib.request.HTTPCookieProcessor)]
        need(len(jars) == 1 and isinstance(jars[0], http.cookiejar.CookieJar),
             "S14_HTTP2_LOGIN_COOKIE_JAR_REQUIRED")
        self.jar = jars[0]

    def open(self, request, *, timeout):
        import io
        from email.parser import BytesHeaderParser
        from tempfile import TemporaryDirectory
        url = request.full_url
        method = request.get_method()
        need(url.startswith(self.ORIGIN + "/api/zapret/") and
             re.fullmatch(r"/api/zapret/[a-zA-Z0-9_/]+", url[len(self.ORIGIN):]) and
             method in ("GET", "POST"), "S14_HTTP2_API_SCOPE")
        self.jar.add_cookie_header(request)
        headers = dict(request.header_items())
        need(any(key.lower() == "cookie" for key in headers), "S14_HTTP2_SESSION_REQUIRED")
        if method == "POST":
            need(any(key.lower() == "x-csrftoken" for key in headers), "S14_HTTP2_CSRF_REQUIRED")
            if not any(key.lower() == "content-type" for key in headers):
                headers["Content-Type"] = "application/x-www-form-urlencoded"
        need(all("\r" not in key + value and "\n" not in key + value
                 for key, value in headers.items()), "S14_HTTP2_HEADER_INVALID")
        with TemporaryDirectory(prefix="g06-http2-") as temp:
            path = Path(temp)
            (path / "request.headers").write_text("".join(
                key + ": " + value + "\n" for key, value in headers.items()), encoding="utf-8")
            argv = [self.CURL, "--disable", "--silent", "--show-error", "--insecure",
                    "--noproxy", "*", "--proto", "=https", "--http2", "--max-redirs", "0",
                    "--max-time", str(timeout), "--max-filesize", str(self.MAX),
                    "--request", method, "--header", "@" + str(path / "request.headers"),
                    "--dump-header", str(path / "response.headers"), "--output", str(path / "response"),
                    "--write-out", "%{http_code} %{http_version}"]
            if method == "POST":
                argv += ["--data-binary", "@-"]
            try:
                result = subprocess.run(argv + [url], input=request.data or b"", capture_output=True,
                                        timeout=timeout + 5, check=False)
            except (OSError, subprocess.TimeoutExpired):
                raise Refusal("S14_HTTP2_TRANSPORT_UNCERTAIN") from None
            need(result.returncode == 0, "S14_HTTP2_TRANSPORT_REFUSED:rc=" + str(result.returncode))
            need(result.stdout == b"200 2", "S14_HTTP2_PROTOCOL_OR_STATUS_REFUSED")
            raw_headers = (path / "response.headers").read_bytes()
            blocks = [block for block in raw_headers.split(b"\r\n\r\n") if block]
            need(bool(blocks) and blocks[-1].startswith(b"HTTP/2 200"), "S14_HTTP2_HEADER_REFUSED")
            metadata = BytesHeaderParser().parsebytes(blocks[-1].split(b"\r\n", 1)[1] + b"\r\n\r\n")
            with (path / "response").open("rb") as stream:
                raw = stream.read(self.MAX + 1)
            need(len(raw) <= self.MAX, "S14_HTTP2_RESPONSE_BOUND")

        class Response(io.BytesIO):
            status = 200
            def geturl(self):
                return url
            def info(self):
                return metadata
        response = Response(raw)
        self.jar.extract_cookies(response, request)
        return response


def multipart_api(web, path, fields, uploads=None):
    timeouts = {"settings/preview": 180, "settings/apply": 640,
                "voice/validate": 45, "voice/saveDraft": 45,
                "voice/previewDraft": 60, "voice/apply": 640}
    need(path in timeouts and isinstance(web.csrf_token, str) and web.csrf_token,
         "S14_TEST_AUTHENTICATED_MULTIPART_REQUIRED")
    # Use the same fixed local guest origin and authenticated cookie opener.
    origin = "https://127.0.0.1"
    boundary = "zapret-" + secrets.token_hex(16)
    req = urllib.request.Request(origin + "/api/zapret/" + path,
        data=multipart_wire(fields, uploads or {}, boundary), method="POST",
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary,
                 "X-CSRFToken": web.csrf_token, "Accept": "application/json",
                 "Referer": origin + "/ui/zapret/voice"})
    try:
        with web.client.open(req, timeout=timeouts[path]) as response:
            need(response.status == 200 and response.geturl().startswith(origin + "/"),
                 "S14_TEST_MULTIPART_HTTP_SCOPE")
            raw = response.read(2 * PART_BYTES + 1)
    except (urllib.error.URLError, OSError):
        raise Refusal("S14_TEST_MULTIPART_TRANSPORT_UNCERTAIN:" + path) from None
    need(len(raw) <= 2 * PART_BYTES, "S14_TEST_MULTIPART_RESPONSE_BOUND")
    try:
        reply = json.loads(raw)
    except ValueError:
        raise Refusal("S14_TEST_MULTIPART_JSON_REQUIRED:" + path) from None
    need(isinstance(reply, dict), "S14_TEST_MULTIPART_OBJECT_REQUIRED")
    return reply


def ipset_fixture(seed):
    text = "".join(f"2001:db8:{seed:x}:{index:x}:1234:5678:9abc:def0\n"
                   for index in range(0x1000, 0x1000 + 3000))
    need(65536 < len(text.encode()) < 262144, "S14_TEST_IPSET_SIZE")
    return text


def domain_fixture(count):
    return "\n".join(f"d{index:05d}.{'a' * 45}.{'b' * 30}.example.com"
                     for index in range(count))


def voice_wire(document, enabled, action, *, omit=False, replacement=None):
    fields = dict(voice_form(document, enabled))
    snapshot = fields.pop("zapret[sync][snapshot]")
    wire = {"schema_version": 1, "kind": "tz6v5-voice-form-manifest",
            "action": action, "snapshot": snapshot}
    uploads = {}
    if replacement is not None:
        fields.pop("zapret[hostlist][discordips]")
        uploads["discordips"] = replacement.encode()
    if omit:
        names = [name + "ips" for name in SERVICES if name + "ips" not in uploads]
        for name in names:
            key = "zapret[hostlist][" + name + "]"
            original = document["zapret"]["hostlist"][name]
            # voice_form authors TARGET for the original lifecycle fixture.
            # A sparse request may omit it only after the actual saved draft
            # proves the same canonical host; every other value must match.
            need(isinstance(original, str) and
                 (fields[key] == original or
                  (name == "telegramips" and fields[key] == TARGET and
                   original.splitlines() == ["192.0.2.42"])),
                 "S14_TEST_OMISSION_NOT_UNCHANGED")
            fields.pop(key)
        wire["unchanged_lists"] = names
    fields["voice_form_manifest"] = json.dumps(wire, separators=(",", ":"))
    return list(fields.items()), uploads


def saved_list(field):
    return ET.fromstring(CONFIG.read_bytes()).findtext("./OPNsense/Zapret/hostlist/" + field) or ""


def transport_voice_draft(web, value):
    doc = web.api("GET", "/api/zapret/voice/load")
    before = CONFIG.read_bytes()
    fields, uploads = voice_wire(doc, False, "validate", replacement=value)
    result = multipart_api(web, "voice/validate", fields, uploads)
    need(result.get("result") == "validated" and result.get("applied") is False and
         CONFIG.read_bytes() == before and not PID.exists() and not JOURNAL.exists(),
         "S14_NATIVE_VOICE_LARGE_VALIDATE_REFUSED_OR_MUTATED")
    fields, uploads = voice_wire(doc, False, "saveDraft", replacement=value)
    result = multipart_api(web, "voice/saveDraft", fields, uploads)
    # Report only fixed predicates, never raw Config or submitted lists.
    checks = {
        "saved": result.get("result") == "saved",
        "not_applied": result.get("applied") is False,
        "discord_exact": saved_list("discordips").splitlines() == value.splitlines(),
        "telegram_exact": saved_list("telegramips").splitlines() == ["192.0.2.42"],
        "args_exact": ET.fromstring(CONFIG.read_bytes()).findtext(
            "./OPNsense/Zapret/voice/telegram/args") == VOICE_ARGS,
        "owner_absent": not PID.exists() and not JOURNAL.exists(),
    }
    if not all(checks.values()):
        print("S14_NATIVE_VOICE_DRAFT_DIAGNOSTIC=" + json.dumps({
            **checks, "requires_review": result.get("requires_review") is True,
            "config_changed": CONFIG.read_bytes() != before,
        }, sort_keys=True), flush=True)
        raise Refusal("S14_NATIVE_VOICE_LARGE_DRAFT_REFUSED")
    print("S14_NATIVE_VOICE_LARGE_VALIDATE_DRAFT=PASS", flush=True)


def transport_voice_preview(web):
    doc = web.api("GET", "/api/zapret/voice/load")
    before = (CONFIG.read_bytes(), JOURNAL.read_bytes(), PID.read_bytes())
    fields, uploads = voice_wire(doc, True, "previewDraft", omit=True)
    need(not uploads, "S14_TEST_UNCHANGED_LIST_REPOSTED")
    result = multipart_api(web, "voice/previewDraft", fields, uploads)
    need(result.get("result") == "previewed" and result.get("selected_profiles") == 1 and
         result.get("saved") is False and result.get("applied") is False and
         (CONFIG.read_bytes(), JOURNAL.read_bytes(), PID.read_bytes()) == before,
         "S14_NATIVE_VOICE_OMITTED_LIST_PREVIEW_REFUSED_OR_MUTATED")
    print("S14_NATIVE_VOICE_OMITTED_LIST_PREVIEW=PASS", flush=True)


def strategy_wire(web, form):
    snapshot = web.api("POST", "/api/zapret/settings/hostlistEditorsRead")
    need(snapshot.get("result") == "ok" and snapshot.get("auto_owned_complete") is True,
         "S14_NATIVE_STRATEGIES_FIVE_SOURCE_SNAPSHOT_REQUIRED")
    sources = {}
    for name, row in snapshot["editors"].items():
        keys = ["owner", "status", "revision"]
        if row["owner"] == "config":
            keys.append("length_bytes")
        sources[name] = {key: row[key] for key in keys}
        sources[name]["changed"] = name == "user_manual"
    manifest = {"schema_version": 1, "kind": "tz6v3-strategies-list-manifest",
                "config_revision": snapshot["config_revision"], "sources": sources}
    return form + [("strategies_lists_manifest", json.dumps(manifest, separators=(",", ":")))]


def transport_strategies_apply(web, form, *, before_submit=None):
    before = (CONFIG.read_bytes(), JOURNAL.read_bytes(), PID.read_bytes())
    form = strategy_wire(web, form)
    # A true >2 MiB same-request Preview exercises multipart reassembly
    # without committing a huge Config or repeating a native activation.
    preview_value = domain_fixture(25000).encode()
    need(2 * PART_BYTES < len(preview_value) < 4 * PART_BYTES, "S14_TEST_HOSTLIST_SIZE")
    preview = multipart_api(web, "settings/preview", form, {"userdomains": preview_value})
    need(preview.get("result") == "preview" and preview.get("status") == "native_checked" and
         preview.get("native_validation", {}).get("mapped_validation") == "native_mapped_valid" and
         preview.get("native_validation", {}).get("engine_native_dry_run") == "passed" and
         preview.get("saved") is False and preview.get("applied") is False and
         (CONFIG.read_bytes(), JOURNAL.read_bytes(), PID.read_bytes()) == before,
         "S14_NATIVE_STRATEGIES_MULTIPART_PREVIEW_REFUSED_OR_MUTATED")
    value = domain_fixture(1700)
    need(len(value.encode()) > 65536, "S14_TEST_HOSTLIST_APPLY_SIZE")
    if before_submit is not None:
        before_submit()
    reply = multipart_api(web, "settings/apply", form, {"userdomains": value.encode()})
    if reply.get("result") == "saved" and reply.get("applied") is True:
        need(saved_list("userdomains").splitlines() == value.splitlines(),
             "S14_NATIVE_STRATEGIES_LARGE_APPLY_BYTES_CHANGED")
        print("S14_NATIVE_STRATEGIES_MULTIPART_PREVIEW_APPLY=PASS", flush=True)
    return reply


def voice(web, enabled, *, multipart=False, replacement=None):
    loaded = web.api("GET", "/api/zapret/voice/load")
    before, cursors = voice_failure_image(), voice_log_cursor()
    if multipart:
        fields, uploads = voice_wire(loaded, enabled, "apply", omit=True, replacement=replacement)
        result = multipart_api(web, "voice/apply", fields, uploads)
    else:
        result = web.api("POST", "/api/zapret/voice/apply", voice_form(loaded, enabled))
    if not (result.get("result") == "saved" and result.get("applied") is True):
        reason = result.get("reason")
        print("G06_VOICE_APPLY_REFUSAL=" + json.dumps({
            "result": result.get("result") if result.get("result") in ("saved", "failed") else "unknown",
            "reason": reason if isinstance(reason, str) and
                      re.fullmatch(r"[a-z0-9-]{1,100}", reason) else "unspecified",
            "requires_review": result.get("requires_review") is True,
            "applied": result.get("applied") is True,
        }), flush=True)
        print("G06_VOICE_NATIVE_DIAGNOSTIC=" +
              json.dumps(voice_failure_report(before,cursors),sort_keys=True),flush=True)
        raise Refusal("G06_VOICE_HTTPS_APPLY_NOT_COMMITTED")


def lab_running_no_action(web, engine_sha, foreign_before, initial):
    """Exact native Stage10 and Stage90 with an installed RUNNING/no-action owner.

    Cancel once the real status.json records Stage10 PASS so this isolated
    lifecycle regression does not spend a full DPI search budget. All state
    and owner checks occur after the Lab's original-FD9 restoration.
    """
    job = None
    finished = False
    stage10_passed = False
    status_file = None
    saved = CONFIG.read_bytes()
    before = json.loads(JOURNAL.read_text())
    manifest = before.get("manifest")
    print("G06_LAB_INITIAL_OWNER=" + json.dumps({
        "phase": before.get("phase") if before.get("phase") in ("committed", "restored") else "other",
        "pin_schema": manifest.get("schema") if isinstance(manifest, dict) and manifest.get("schema") in (1, 2) else None,
    }), flush=True)
    start = web.api("POST", "/api/zapret/strategy_lab/start", {
        "target": "yandex.ru", "mode": "standard", "language": "ru",
        "enable_quic": "0", "ipv6_enabled": "0",
    })
    need(start.get("status") == "ok" and
         start.get("state") == "queued" and
         isinstance(start.get("job_id"), str) and
         re.fullmatch(r"job\.[A-Za-z0-9]{4,40}", start["job_id"]) is not None,
         "G11_NO_ACTION_NATIVE_LAB_NOT_QUEUED:" +
         json.dumps({k: str(start.get(k, ""))[:240] for k in (
             "status", "state", "reason", "message", "job_id", "transient")},
                    ensure_ascii=False, sort_keys=True))
    job = start["job_id"]
    status_file = Path("/var/run/zapret2-restyle/strategy-lab/jobs") / job / "status.json"
    report = {}
    try:
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            observed = web.api("POST", "/api/zapret/strategy_lab/status",
                               {"job_id": job})
            need(observed.get("job_id") == job and observed.get("state") in (
                "queued", "running", "cancel_requested", "completed", "error"),
                "G11_NO_ACTION_NATIVE_LAB_STATUS_INVALID")
            try:
                state = json.loads(status_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {}
            stages = state.get("stages", [])
            if isinstance(stages, list):
                stage10_passed = stage10_passed or any(
                    isinstance(row, dict) and str(row.get("number")) == "10"
                    and row.get("status") == "PASS" for row in stages
                )
            if observed["state"] in ("completed", "error"):
                report = web.api("POST", "/api/zapret/strategy_lab/result",
                                 {"job_id": job})
                finished = True
                break
            # One read-only Stage10 witness is enough for this lifecycle test;
            # request normal cancellation rather than waiting for Stage50/60.
            if stage10_passed and observed["state"] == "running":
                web.api("POST", "/api/zapret/strategy_lab/cancel",
                        {"job_id": job})
            time.sleep(1)
        need(finished, "G11_NO_ACTION_NATIVE_LAB_TERMINAL_TIMEOUT")
        stages = report.get("stages", [])
        # Diagnostic only: fixed stage numbers/statuses, never free-form
        # target, Config, candidate args, command output or response text.
        print("G06_NO_ACTION_LAB_TERMINAL=" + json.dumps({
            "state": report.get("state") if report.get("state") in ("completed", "error") else "unknown",
            "outcome": report.get("outcome") if report.get("outcome") in ("PASS", "FAIL", "ERROR", "CANCELLED", "INCOMPLETE") else "unknown",
            "stages": [{"number": str(row.get("number")), "status": row.get("status")}
                       for row in stages if isinstance(row, dict) and
                       str(row.get("number")) in ("10","20","30","40","50","60","70","80","90","99") and
                       row.get("status") in ("PASS","FAIL","ERROR","TIMEOUT","SKIP","CANCELLED","RUNNING")]
                       if isinstance(stages, list) else [],
            "restoration_verified": report.get("restoration", {}).get("verified") is True
                                    if isinstance(report.get("restoration"), dict) else False,
        }, sort_keys=True), flush=True)
        if not (isinstance(stages, list) and any(
                isinstance(row, dict) and str(row.get("number")) == "10"
                and row.get("status") == "PASS" for row in stages)):
            log = Path("/var/log/zapret2/strategy-lab") / (job + ".log")
            if log.is_file() and not log.is_symlink() and log.stat().st_size <= 1024 * 1024:
                codes = [line for line in log.read_text(errors="replace").splitlines()
                         if re.fullmatch(r"S13_LAB_DURABLE_(?:CAPTURE|AUTHORIZE|COMPLETE)_REFUSED=[a-z0-9-]{1,80}|ERROR: shared Apply operation cannot advance: (?:bound-start-preflight:[a-z-]+|nonauto-[a-z-]+)", line)]
                print("G06_LAB_FIXED_REFUSALS=" + json.dumps(codes[-12:]), flush=True)
            raise Refusal("G11_NO_ACTION_STAGE10_FALSE_INCOMPLETE")
        need(any(isinstance(row, dict) and str(row.get("number")) == "90"
                 and row.get("status") == "PASS" for row in stages),
             "G11_NO_ACTION_STAGE90_FAILED")
        restored = report.get("restoration", {})
        need(isinstance(restored, dict) and
             restored.get("verified") is True and
             restored.get("initial_state") == "RUNNING" and
             restored.get("final_state") == "RUNNING" and
             restored.get("strategy_unchanged") is True and
             restored.get("temporary_runtime_clean") is True,
             "G11_NO_ACTION_RUNNING_OWNER_NOT_RESTORED")
        need(web.api("POST", "/api/zapret/strategy_lab/status",
                     {"job_id": "@active"}).get("status") == "idle",
             "G11_NO_ACTION_LAB_ACTIVE_JOB_NOT_CLEARED")
        after = running(engine_sha, foreign_before, 0, 0, "strategies")
        need(after["id"] == initial["id"] and
             CONFIG.read_bytes() == saved and not after["rules"],
             "G11_NO_ACTION_FD9_OWNER_OR_CONFIG_DRIFT")
        return {"stage10": "PASS", "stage90": "PASS",
                "initial_state": "RUNNING", "final_state": "RUNNING",
                "restoration_verified": True, "lab_outcome": report.get("outcome"),
                "job_id": job}
    finally:
        if job is not None and not finished:
            try:
                web.api("POST", "/api/zapret/strategy_lab/cancel",
                        {"job_id": job})
            except (RuntimeError, OSError, ValueError):
                pass



def lab_running_stage50(web, engine_sha, foreign_before, initial):
    """Real RUNNING + populated ordinary + Voice candidate-runtime witness.

    This advances past Stage10 (where old G06 canceled), then cancels
    through the native API only after Stage50 finishes. Public TCP-negative
    connectivity is a candidate readiness control, not YouTube DPI proof.
    """
    g09 = module("stage2-opnsense-g09-stage60.py")
    target = g09.qualify_negative_control()
    saved = CONFIG.read_bytes()
    artifact_names = ("traffic-user.conf", "traffic.conf", "tcp-ports.txt",
                      "udp-ports.txt", "voice-plan.json")
    before_hashes = {name: hashlib.sha256((ACTIVE / name).read_bytes()).hexdigest()
                     for name in artifact_names}
    need(running(engine_sha, foreign_before, 1, 1, "strategies") == initial,
         "G11_RUNNING_STAGE50_INITIAL_SHARED_OWNER_CHANGED")
    job = None
    finished = False
    cancel_sent = False
    stage50_pass = False
    try:
        start = web.api("POST", "/api/zapret/strategy_lab/start", {
            "target": target, "mode": "standard", "language": "ru",
            "enable_quic": "0", "ipv6_enabled": "0",
        })
        job = start.get("job_id")
        need(start.get("status") == "ok" and start.get("state") == "queued" and
             isinstance(job, str) and
             re.fullmatch(r"job\.[A-Za-z0-9]{4,40}", job) is not None,
             "G11_RUNNING_STAGE50_JOB_NOT_QUEUED")
        status_file = Path("/var/run/zapret2-restyle/strategy-lab/jobs") / job / "status.json"
        report = {}
        deadline = time.monotonic() + 420
        while time.monotonic() < deadline:
            state = web.api("POST", "/api/zapret/strategy_lab/status",
                            {"job_id": job})
            need(state.get("job_id") == job and state.get("state") in
                 ("queued", "running", "cancel_requested", "completed", "error"),
                 "G11_RUNNING_STAGE50_JOB_STATUS_INVALID")
            try:
                snapshot = json.loads(status_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                snapshot = {}
            stages = snapshot.get("stages", [])
            if isinstance(stages, list):
                stage50 = [x for x in stages if isinstance(x, dict) and
                           str(x.get("number")) == "50"]
                need(len(stage50) <= 1, "G11_RUNNING_STAGE50_DUPLICATE_STAGE")
                if stage50:
                    need(stage50[0].get("status") not in ("ERROR", "FAIL", "TIMEOUT"),
                         "G11_RUNNING_STAGE50_INFRASTRUCTURE_FAILED")
                    stage50_pass |= stage50[0].get("status") == "PASS"
            if state["state"] in ("completed", "error"):
                report = web.api("POST", "/api/zapret/strategy_lab/result",
                                 {"job_id": job})
                finished = True
                break
            if stage50_pass and not cancel_sent and state["state"] == "running":
                web.api("POST", "/api/zapret/strategy_lab/cancel", {"job_id": job})
                cancel_sent = True
            time.sleep(1)
        need(finished and stage50_pass and report.get("state") == "completed" and
             report.get("initial_service_state") == "RUNNING" and
             report.get("target") == target and report.get("target_type") == "ip",
             "G11_RUNNING_STAGE50_NOT_COMPLETED")
        stages = report.get("stages", [])
        for number in ("10", "20", "30", "40", "50", "90", "99"):
            found = [x for x in stages if isinstance(x, dict) and
                     str(x.get("number")) == number]
            need(len(found) == 1 and found[0].get("status") == "PASS",
                 "G11_RUNNING_STAGE50_MISSING_PASS_" + number)
        smoke = g09.artifact(job, "candidate-smoke.json")
        families = smoke.get("families")
        completed = smoke.get("completed")
        need(type(completed) is int and completed > 0 and
             isinstance(families, list) and len(families) == completed,
             "G11_RUNNING_STAGE50_CANDIDATES_MISSING")
        for family in families:
            runtime = family.get("runtime") if isinstance(family, dict) else None
            need(isinstance(runtime, dict) and family.get("error") is not True and
                 runtime.get("ready") is True and
                 runtime.get("process_identity") is True and
                 runtime.get("socket_ready") is True and
                 runtime.get("log_clean") is True and
                 runtime.get("failure_kind", "") == "" and
                 type(runtime.get("stable_checks")) is int and
                 runtime["stable_checks"] >= 2,
                 "G11_RUNNING_STAGE50_UNREADY_" +
                 str(family.get("id") if isinstance(family, dict) else "unknown"))
        restoration = report.get("restoration")
        need(isinstance(restoration, dict) and
             restoration.get("verified") is True and
             restoration.get("initial_state") == "RUNNING" and
             restoration.get("final_state") == "RUNNING" and
             restoration.get("strategy_unchanged") is True and
             restoration.get("temporary_runtime_clean") is True,
             "G11_RUNNING_STAGE50_STAGE90_UNSAFE")
        need(web.api("POST", "/api/zapret/strategy_lab/status",
                     {"job_id": "@active"}).get("status") == "idle",
             "G11_RUNNING_STAGE50_ACTIVE_JOB_NOT_CLEARED")
        need(not (Path("/var/run") / f"zapret2-lab-hostlist-{job}").exists(),
             "G11_RUNNING_STAGE50_SHADOW_HOSTLIST_LEAK")
        after = running(engine_sha, foreign_before, 1, 1, "strategies")
        after_hashes = {name: hashlib.sha256((ACTIVE / name).read_bytes()).hexdigest()
                        for name in artifact_names}
        need(after["id"] == initial["id"] and
             after["rules"] == initial["rules"] and
             saved == CONFIG.read_bytes() and before_hashes == after_hashes,
             "G11_RUNNING_STAGE50_CONFIG_IPFW_RUNTIME_OR_FD9_DRIFT")
        return {"stage50": "PASS", "ready_candidates": completed,
                "stage90": "PASS", "stage99": "PASS",
                "initial_state": "RUNNING", "final_state": "RUNNING",
                "original_fd9_and_user_state_preserved": True,
                "network_control": "routed_public_tcp_negative",
                "real_dpi_bypass_tested": False}
    finally:
        if job is not None and not finished:
            try:
                web.api("POST", "/api/zapret/strategy_lab/cancel", {"job_id": job})
            except (RuntimeError, OSError, ValueError):
                pass



def execute():
    need(os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("ZAPRET2_NATIVE_BUILD_CI") == "1" and
         os.environ.get("ZAPRET2_G06_SHARED_NATIVE") == "1" and
         os.uname().sysname == "FreeBSD" and os.geteuid() == 0 and
         Path("/usr/local/opnsense").is_dir() and ENGINE.is_file(),
         "G06_DISPOSABLE_NATIVE_GUEST_REQUIRED")
    # vmactions sync=tar deliberately has no .git directory inside the guest.
    # The preceding G04 step has already built and installed the SAME native
    # archive using the CI-pinned source identity, then reinstalled that exact
    # physical package and attested its contents. Reuse that native witness.
    head = os.environ.get("ZAPRET2_NATIVE_PROJECT_SHA", "")
    need(re.fullmatch(r"[a-f0-9]{40}", head) is not None,
         "G06_CI_PROJECT_SHA_NOT_QUALIFIED")
    package = ROOT.parent / "dist" / (
        "os-zapret2-restyle-" + version_from_file() + "_" +
        revision_from_makefile() + ".pkg")
    need(package.is_file() and not package.is_symlink() and
         package.stat().st_size > 1024,
         "G06_G04_EXACT_NATIVE_ARCHIVE_NOT_RETAINED")
    binary_sha = hashlib.sha256(ENGINE.read_bytes()).hexdigest()
    initial = CONFIG.read_bytes()
    cfg = ET.fromstring(initial).find("./OPNsense/Zapret")
    need(cfg is not None and cfg.findtext("general/enabled") == "0" and
         not (cfg.findtext("general/waninterface") or "") and
         not (cfg.findtext("strategy/trafficargs") or "") and
         not (cfg.findtext("hostlist/youtubedomains") or "") and
         cfg.findtext("voice/telegram/enabled") == "0",
         "G06_G04_EMPTY_SAVED_CONFIG_NOT_PRESENT")
    before = prestart_rule_sets()
    need(not PID.exists() and not PID.is_symlink() and
         not JOURNAL.exists() and not JOURNAL.is_symlink(),
         "G06_G04_LEFT_ACTIVE_OR_SEALED_OWNER")
    http_mod = module("stage2-opnsense-real-native-voice-http.py")
    boot = module("stage2-opnsense-real-native-boot-syshook.py")
    preserved = boot.config_except_model(initial)
    web = http_mod.GuestHttps()
    http_mod.login(web)
    web.client = BrowserProtocolApi(web.client)
    # Read-only negotiated-protocol admission before any multipart mutation.
    voice_form(web.api("GET", "/api/zapret/voice/load"), False)
    print("S14_NATIVE_HTTPS_HTTP2=PASS", flush=True)
    transport_voice_draft(web, ipset_fixture(0x5a5a))

    # This fixture intentionally keeps user HOSTLISTs empty and later adds
    # a profile without explicit targets. Select All through the real form:
    # default List would correctly require nonempty registered targets.
    strategies(web, "", first=True, target_mode="all", before_submit=await_strategy_apply_idle)
    require_all_target_mode()
    foreign_before = first_foreign_rules(before)
    empty_initial = running(binary_sha, foreign_before, 0, 0, "strategies")
    lab_empty = lab_running_no_action(web, binary_sha, foreign_before, empty_initial)
    transport_voice_preview(web)
    changed_ipset = ipset_fixture(0x6b6b)
    voice(web, True, multipart=True, replacement=changed_ipset)
    need(saved_list("discordips").splitlines() == changed_ipset.splitlines(),
         "S14_NATIVE_VOICE_LARGE_APPLY_BYTES_CHANGED")
    print("S14_NATIVE_VOICE_LARGE_APPLY=PASS", flush=True)
    only = running(binary_sha, foreign_before, 1, 0, "voice")
    need(only["id"] != empty_initial["id"] and
         only["pid"] != empty_initial["pid"],
         "G06_VOICE_ONLY_OWNER_NOT_ROTATED")

    stale, uploads = voice_wire(web.api("GET", "/api/zapret/voice/load"), True, "apply", omit=True)
    need(not uploads, "S14_TEST_STALE_LIST_REPOSTED")
    wire = json.loads(dict(stale)["voice_form_manifest"])
    wire["snapshot"] = "f" * 64
    stale = [(key, json.dumps(wire, separators=(",", ":")) if key == "voice_form_manifest" else value)
             for key, value in stale]
    saved = CONFIG.read_bytes()
    refused = multipart_api(web, "voice/apply", stale)
    need(refused.get("result") == "failed" and
         refused.get("applied") is False and CONFIG.read_bytes() == saved and
         running(binary_sha, foreign_before, 1, 0, "voice") == only,
         "G06_STALE_VOICE_CHANGED_COMMON_OWNER")

    strategies(web, ORDINARY, transport=True, before_submit=await_strategy_apply_idle)
    combined = running(binary_sha, foreign_before, 1, 1, "strategies")
    need(combined["id"] != only["id"] and combined["pid"] != only["pid"],
         "G06_COMBINED_OWNER_NOT_ROTATED")
    # Owner-live _47 had /var/run/zapret2-restyle = 0750 root:wheel.
    # Reproduce the inaccessible ancestor on the disposable native guest;
    # restore its original mode even if the Stage50 assertion fails.
    private_run = Path("/var/run/zapret2-restyle")
    need(private_run.is_dir() and private_run.stat().st_uid == 0,
         "G11_STAGE50_NATIVE_RUNTIME_PARENT_UNTRUSTED")
    private_mode = stat.S_IMODE(private_run.stat().st_mode)
    try:
        private_run.chmod(0o750)
        need(stat.S_IMODE(private_run.stat().st_mode) == 0o750,
             "G11_STAGE50_PRIVATE_PARENT_MODE_NOT_0750")
        lab_running = lab_running_stage50(web, binary_sha, foreign_before, combined)
        need(stat.S_IMODE(private_run.stat().st_mode) == 0o750,
             "G11_STAGE50_RUNTIME_ANCESTOR_WAS_LOOSENED")
    finally:
        private_run.chmod(private_mode)
    strategies(web, "", before_submit=await_strategy_apply_idle)
    back = running(binary_sha, foreign_before, 1, 0, "strategies")
    need(back["id"] != combined["id"] and back["rules"] == only["rules"],
         "G06_REMOVING_LAST_ORDINARY_DID_NOT_RESTORE_VOICE_ONLY")
    voice(web, False, multipart=True)
    need(saved_list("discordips").splitlines() == changed_ipset.splitlines(),
         "S14_NATIVE_OMITTED_VOICE_APPLY_LIST_CHANGED")
    print("S14_NATIVE_VOICE_OMITTED_LIST_APPLY=PASS", flush=True)
    empty = running(binary_sha, foreign_before, 0, 0, "voice")
    need(empty["id"] != back["id"] and not empty["rules"],
         "G06_LAST_VOICE_OFF_LEFT_IPFW")

    output("/usr/local/sbin/configctl", "zapret", "stop", timeout=180)
    status = run(str(SERVICE), "status")
    owned_now, other_now = rule_sets()
    need(status.returncode == 1 and not PID.exists() and
         not owned_now and other_now == foreign_before and
         owner("voice") == empty["id"],
         "G06_NATIVE_EMPTY_STOP_NOT_CLEAN")
    output("/usr/local/sbin/configctl", "zapret", "start", timeout=300)
    restarted = running(binary_sha, foreign_before, 0, 0, "voice")
    need(restarted["id"] == empty["id"] and restarted["pid"] != empty["pid"],
         "G06_NATIVE_EMPTY_RESTART_LOST_SAVED_OWNER")
    voice(web, True, multipart=True)
    need(saved_list("discordips").splitlines() == changed_ipset.splitlines(),
         "S14_NATIVE_VOICE_OMITTED_APPLY_BYTES_CHANGED")
    print("S14_NATIVE_VOICE_OMITTED_APPLY=PASS", flush=True)
    final = running(binary_sha, foreign_before, 1, 0, "voice")
    need(final["id"] != restarted["id"] and final["rules"] == only["rules"],
         "G06_NATIVE_VOICE_REENABLE_NOT_SCOPED")
    need(boot.config_except_model(CONFIG.read_bytes()) == preserved and
         not (ET.fromstring(CONFIG.read_bytes()).findtext(
             "./OPNsense/Zapret/strategy/trafficargs") or ""),
         "G06_FOREIGN_XML_CHANGED_OR_STRATEGY_BACKFILLED")
    output("/usr/local/sbin/configctl", "zapret", "stop", timeout=180)
    post, foreign_post = rule_sets()
    need(not PID.exists() and not post and foreign_post == foreign_before,
         "G06_FINAL_STOP_CHANGED_FOREIGN_IPFW")
    return {"status": "PASS_G06_REAL_NATIVE_SHARED_VOICE_ONLY",
            "source_sha": head, "engine_sha256": binary_sha,
            "source_provenance": "reused exact G04 native package witness",
            "real_no_action_engine": True,
            "native_lab_no_action": lab_empty,
            "native_lab_running_stage50": lab_running,
            "voice_only_zero_ordinary_rules": True,
            "voice_combined_voice_empty_transitions": True,
            "common_original_fd9_https_owner": True,
            "stop_start_empty_reenable_voice": True,
            "stale_snapshot_refused_before_mutation": True,
            "s14_native_large_multipart_and_unchanged_voice": True,
            "foreign_ipfw_and_config_preserved": True,
            "post_activation_failure_rollback_tested": False,
            "real_voice_media_tested": False, "owner_live_tested": False}


def main():
    if sys.argv[1:] == ["--self-test"]:
        fast()
        return 0
    try:
        need(sys.argv[1:] == ["run"], "G06_RUN_OR_SELF_TEST_REQUIRED")
        value = execute()
    except (Refusal, OSError, ValueError, TypeError, KeyError,
            ET.ParseError, subprocess.TimeoutExpired) as error:
        print("G06_NATIVE_SHARED=REFUSED:" + str(error), file=sys.stderr)
        return 2
    print("G06_NATIVE_SHARED=" + json.dumps(value, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
