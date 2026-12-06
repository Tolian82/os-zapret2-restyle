#!/usr/bin/env python3
"""Bounded FreeBSD IPFW adapter for shared Strategies/Voice firewall work.

The common firewall invokes the shared release path only under the existing
lifecycle FD9. The caller retains the previously installed release and table
snapshots until its whole-runtime commit. Public Apply is integrated separately.
The class still defaults to read-only; importing the module touches no kernel.

No shell execution, arbitrary table/rule names, unbounded subprocess output,
or automatic adoption of existing/foreign rule numbers is permitted.
"""
from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
from typing import Callable, Sequence

from ipset_policy import IPSetError, MAX_MANIFEST_BYTES, parse_ipset

from voice_firewall_transaction import (
    SERVICES, TABLE_PREFIX, VoiceFirewallError,
    prepare_desired, apply_transaction, rollback_uncommitted,
    cleanup_committed, verify_prior_state, checked_transition_range, verify_staged_state,
)

MAX_IPFW_OUTPUT = 2 * 1024 * 1024
MAX_LINES = 8192
MAX_TABLE_ENTRIES = 4096
MAX_ARGS = 24
RULE_LINE = re.compile(r"^\s*([0-9]{1,5})\s+(.+?)\s*$")
RULE_COUNTER_LINE = re.compile(r"^\s*([0-9]{1,5})\s+([0-9]{1,20})\s+([0-9]{1,20})\s+(.+?)\s*$")
TABLE_ENTRY = re.compile(r"^\s*(\S+)(?:\s+([0-9]+))?\s*$")
INTERFACE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,63}$")
NUMERIC_PORTS = re.compile(r"^[0-9,-]{1,1024}$")
# FreeBSD ipfw table info for an absent table varies across versions.
# Only these explicit errors mean nonexistence; any other error fails closed.
MISSING_TABLE = re.compile(
    r"(table.+(?:does not exist|not found|no such table)|"
    r"(?:does not exist|no such table).+table)",
    re.IGNORECASE,
)


class IPFWAdapterError(VoiceFirewallError):
    pass


# Exact, fixed FreeBSD rule-add errno lines only. Never copy unknown native
# text, paths, rule tokens, addresses or multiline output to the receipt.
IPFW_ADD_STDERR_EXCERPTS = {
    "invalid-argument": "ipfw: getsockopt(IP_FW_XADD): Invalid argument",
    "operation-not-permitted": "ipfw: getsockopt(IP_FW_XADD): Operation not permitted",
    "permission-denied": "ipfw: getsockopt(IP_FW_XADD): Permission denied",
    "no-buffer-space": "ipfw: getsockopt(IP_FW_XADD): No buffer space available",
    "out-of-memory": "ipfw: getsockopt(IP_FW_XADD): Cannot allocate memory",
    "file-exists": "ipfw: getsockopt(IP_FW_XADD): File exists",
    "no-such-process": "ipfw: getsockopt(IP_FW_XADD): No such process",
}


def _ipfw_add_stderr_code(stderr: str) -> str | None:
    if type(stderr) is not str:
        return None
    for code, excerpt in IPFW_ADD_STDERR_EXCERPTS.items():
        if stderr == excerpt or stderr == excerpt + "\n":
            return code
    return None


class IPFWRuleAddRejected(IPFWAdapterError):
    """An admitted native IPFW rule-add command returned nonzero."""

    def __init__(self, message: str, *, stderr_code: str | None = None):
        super().__init__(message)
        self.stderr_code = (stderr_code if type(stderr_code) is str and
                            stderr_code in IPFW_ADD_STDERR_EXCERPTS else None)


def require_lifecycle_lock() -> None:
    """Attest the existing common FD9; never acquire a separate lock."""
    if platform.system() != "FreeBSD" or os.geteuid() != 0:
        raise IPFWAdapterError("native IPFW actions require FreeBSD root")
    lock = "/var/run/zapret2-lifecycle.lock"
    try:
        held, actual = os.fstat(9), os.stat(lock, follow_symlinks=False)
    except OSError as error:
        raise IPFWAdapterError("existing lifecycle FD9 is required") from error
    if not stat.S_ISREG(actual.st_mode) or actual.st_uid != 0 or \
       actual.st_dev != held.st_dev or actual.st_ino != held.st_ino:
        raise IPFWAdapterError("FD9 is not the existing Zapret2 lifecycle lock")
    probe = os.open(lock, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
    try:
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                raise
        else:
            fcntl.flock(probe, fcntl.LOCK_UN)
            raise IPFWAdapterError("FD9 is open but the lifecycle lock is not held")
    finally:
        os.close(probe)


def checked_table_name(name: str) -> str:
    if name not in (
        TABLE_PREFIX + service + suffix
        for service in SERVICES
        for suffix in ("", "_stage")
    ):
        raise IPFWAdapterError("table is outside Voice-owned name allowlist")
    return name


def checked_rule_number(number: int, first: int, last: int) -> int:
    if type(number) is not int or not first <= number <= last <= 65534:
        raise IPFWAdapterError("rule number outside plugin-owned interval")
    return number


def checked_table_ip(value: str, *, readback: bool = False) -> str:
    """One canonical semantic address policy for both native IPFW families.

    FreeBSD prints /32 and /128 host keys and may use another IPv6 textual
    spelling. Normalize only on readback, *never* relax generated inputs.
    Input /0, zone indexes, host bits and IPv4-mapped IPv6 remain forbidden.
    """
    if not isinstance(value, str) or not value or len(value) > 128:
        raise IPFWAdapterError("invalid Voice IPv4/IPv6 table key")
    try:
        normalized, _ = parse_ipset(value.encode("utf-8"), "Voice IPFW table key")
    except (IPSetError, UnicodeError) as error:
        raise IPFWAdapterError("invalid Voice IPv4/IPv6 table key") from error
    canonical = normalized.rstrip("\n")
    if not canonical or "\n" in canonical or (not readback and canonical != value):
        raise IPFWAdapterError("noncanonical Voice IPv4/IPv6 table key")
    return canonical


def checked_rule_argv(argv: Sequence[str]) -> list[str]:
    if not isinstance(argv, (list, tuple)) or not 14 <= len(argv) <= 15 or any(
        not isinstance(token, str) for token in argv
    ):
        raise IPFWAdapterError("unexpected owned rule structure")
    # One AND ONLY one additional inbound native Auto-detect rule form:
    # TCP RST replies from an already-verified captured destination port.
    # It is manifest-owned and rollbacks use the same ordinary transaction.
    if (len(argv) == 15 and argv[:5] == [
            "divert", argv[1], "tcp", "from", "any"] and
            argv[6:11] == ["to", "any", "tcpflags", "rst", "in"] and
            argv[11:14] == ["not", "diverted", "recv"] and
            argv[1].isdecimal() and 1 <= int(argv[1]) <= 65535 and
            INTERFACE.fullmatch(argv[14]) and
            NUMERIC_PORTS.fullmatch(argv[5])):
        for token in argv[5].split(","):
            terms = token.split("-")
            if not 1 <= len(terms) <= 2 or any(
                    not part.isdecimal() or not 1 <= int(part) <= 65535
                    for part in terms) or int(terms[0]) > int(terms[-1]):
                raise IPFWAdapterError("invalid inbound auto TCP port selector")
        return list(argv)
    if argv[:6] != ["divert", argv[1], argv[2], "from", "any", "to"] or \
       not argv[1].isdecimal() or not 1 <= int(argv[1]) <= 65535 or \
       argv[2] not in ("udp", "tcp"):
        raise IPFWAdapterError("invalid IPFW divert/protocol")
    if argv[-7:-1] != ["out", "not", "diverted", "not", "sockarg", "xmit"] or \
       not INTERFACE.fullmatch(argv[-1]):
        raise IPFWAdapterError("unsafe WAN or missing divert loop guard")
    if argv[6] == "any":
        if len(argv) != 15:
            raise IPFWAdapterError("ordinary rule requires a port selector")
    elif argv[6] not in (f"table({TABLE_PREFIX}{service})" for service in SERVICES) or \
         argv[2] != "udp":
        raise IPFWAdapterError("destination scope outside Voice owned address tables")
    if len(argv) == 15:
        selector = argv[7]
        if not NUMERIC_PORTS.fullmatch(selector):
            raise IPFWAdapterError("unsafe UDP/TCP port selector")
        for token in selector.split(","):
            terms = token.split("-")
            if not 1 <= len(terms) <= 2 or any(
                not part.isdecimal() or not 1 <= int(part) <= 65535 for part in terms
            ) or int(terms[0]) > int(terms[-1]):
                raise IPFWAdapterError("invalid UDP/TCP port interval")
    return list(argv)


class FreeBSDIPFWAdapter:
    """Narrow IPFW process adapter with injectable runner for CI fixtures."""

    def __init__(self, rule_base: int, rule_max: int,
                 ipfw_binary: str = "/sbin/ipfw",
                 *, allow_mutations: bool = False,
                 runner: Callable | None = None):
        if type(rule_base) is not int or type(rule_max) is not int or \
           not 1 <= rule_base <= rule_max <= 65534:
            raise IPFWAdapterError("invalid Voice owned rule interval")
        if ipfw_binary != "/sbin/ipfw":
            raise IPFWAdapterError("unsupported IPFW executable path")
        # Only current ordinary/Voice rules may be changed by this adapter.
        # No rule-expression/collision scan; this is a numeric argument guard.
        if allow_mutations and not (19000 <= rule_base <= rule_max <= 19099):
            raise IPFWAdapterError("IPFW mutation outside allocated 19000..19099")
        self.rule_base, self.rule_max = rule_base, rule_max
        self.binary = ipfw_binary
        self.allow_mutations = allow_mutations
        self.runner = runner or subprocess.run

    def _run(self, *args: str, modifying: bool = False, allow_missing: bool = False):
        if modifying and not self.allow_mutations:
            raise IPFWAdapterError("Voice adapter is read-only until lifecycle preflight")
        if len(args) > MAX_ARGS or any(
            not isinstance(x, str) or not x or "\x00" in x for x in args
        ):
            raise IPFWAdapterError("invalid IPFW command tokens")
        result = self.runner(
            [self.binary, *args],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=15, check=False
        )
        if len(result.stdout) + len(result.stderr) > MAX_IPFW_OUTPUT:
            raise IPFWAdapterError("IPFW command output exceeds bound")
        if result.returncode != 0:
            # FreeBSD 15 table-info lookup of an absent Voice table returns
            # sysexits 71 with "failed to request table info: No such process".
            # Accept it ONLY for this read-only lookup, never for unrelated
            # read commands, IPFW mutation, permissions or unexpected output.
            if allow_missing and len(args) == 3 and args[0] == "table" and args[2] == "info":
                if MISSING_TABLE.search(result.stderr) or (
                    result.returncode == 71 and
                    result.stderr.strip() ==
                    "ipfw: failed to request table info: No such process"
                ):
                    return None
            # Distinguish only a real rejected native rule-add command.
            # Only an exact allowlisted line from this command's stderr can
            # produce a finite diagnostic code; never forward native output.
            if modifying and len(args) >= 3 and args[:2] == ("-qf", "add"):
                raise IPFWRuleAddRejected("IPFW rule add command refused",
                    stderr_code=_ipfw_add_stderr_code(result.stderr))
            raise IPFWAdapterError("IPFW command failed: operation not completed")
        return result.stdout

    def _parse_rule_listing(self, text: str) -> dict[int, list[str]]:
        lines = text.splitlines()
        if len(lines) > MAX_LINES:
            raise IPFWAdapterError("IPFW rule listing is too large")
        rules: dict[int, list[str]] = {}
        for line in lines:
            if not line.strip():
                continue
            match = RULE_LINE.fullmatch(line)
            if match is None:
                raise IPFWAdapterError("unexpected IPFW list format")
            number, body = int(match.group(1)), match.group(2)
            if not self.rule_base <= number <= self.rule_max:
                continue
            if number in rules:
                raise IPFWAdapterError("duplicate IPFW rule number")
            # FreeBSD normalizes rules in 'ipfw list'; unsupported syntax
            # must NOT be accepted as plugin-owned or silently discarded.
            words = body.split()
            rules[number] = checked_rule_argv(words)
        return rules

    def list_rules(self, first: int, last: int) -> dict[int, list[str]]:
        if first != self.rule_base or last != self.rule_max:
            raise IPFWAdapterError("Voice requested rules outside owned range")
        output = self._run("-q", "list")
        return self._parse_rule_listing(output)

    def rule_counters(self, number: int, expected: list[str]) -> tuple[int, int]:
        """Read only one already-attested owned IPFW rule's packet/byte counts.

        The caller verifies the whole rule manifest first. Even at that
        point, refuse swapped/malformed show output rather than attribute
        another kernel rule's counters to this Voice profile.
        """
        checked_rule_number(number, self.rule_base, self.rule_max)
        if checked_rule_argv(expected) != expected:
            raise IPFWAdapterError("untrusted expected IPFW counter rule")
        output = self._run("show", str(number))
        lines = [line for line in output.splitlines() if line.strip()]
        if len(lines) != 1:
            raise IPFWAdapterError("ambiguous IPFW rule counter listing")
        match = RULE_COUNTER_LINE.fullmatch(lines[0])
        if match is None or int(match.group(1)) != number or \
           checked_rule_argv(match.group(4).split()) != expected:
            raise IPFWAdapterError("IPFW rule changed while reading counters")
        packets, bytes_ = int(match.group(2)), int(match.group(3))
        if packets > 2**64 - 1 or bytes_ > 2**64 - 1:
            raise IPFWAdapterError("IPFW counters out of range")
        return packets, bytes_

    def get_table(self, name: str) -> list[str] | None:
        name = checked_table_name(name)
        info = self._run("table", name, "info", allow_missing=True)
        if info is None:
            return None
        # Different installed table kinds (flow, iface, number) must not be
        # adopted as Voice mixed-family destination tables.
        if not re.search(r"(?im)\btype\s*:\s*addr\b", info):
            raise IPFWAdapterError("existing IPFW table is not address type")
        output = self._run("table", name, "list")
        values: list[str] = []
        for line in output.splitlines():
            if not line.strip():
                continue
            match = TABLE_ENTRY.fullmatch(line)
            if not match:
                raise IPFWAdapterError("unexpected IPFW table listing format")
            raw_address = match.group(1)
            # A native /32 or /128 host key is equivalent to a canonical
            # managed host. Never permit truncation, /0 or a foreign family.
            address = checked_table_ip(raw_address, readback=True)
            if address in values:
                raise IPFWAdapterError("duplicate IPv4/IPv6 in IPFW table")
            values.append(address)
            if len(values) > MAX_TABLE_ENTRIES:
                raise IPFWAdapterError("IPFW table exceeds configured bounds")
        return values

    def create_table(self, name: str) -> None:
        self._run("-q", "table", checked_table_name(name), "create", "type", "addr",
                  modifying=True)

    def destroy_table(self, name: str) -> None:
        self._run("-q", "table", checked_table_name(name), "destroy", modifying=True)

    def add_table_entry(self, name: str, address: str) -> None:
        self._run("-q", "table", checked_table_name(name), "add",
                  checked_table_ip(address), modifying=True)

    def swap_tables(self, active: str, stage: str) -> None:
        if not (active.startswith(TABLE_PREFIX) and stage == active + "_stage" and
                active in (TABLE_PREFIX + service for service in SERVICES)):
            raise IPFWAdapterError("invalid Voice table swap pair")
        self._run("-q", "table", active, "swap", stage, modifying=True)

    def delete_rule(self, number: int) -> None:
        number = checked_rule_number(number, self.rule_base, self.rule_max)
        self._run("-q", "delete", str(number), modifying=True)

    def add_rule(self, number: int, argv: Sequence[str]) -> None:
        number = checked_rule_number(number, self.rule_base, self.rule_max)
        arguments = checked_rule_argv(argv)
        self._run("-qf", "add", str(number), *arguments, modifying=True)


def _verify_shared_voice_engine(release: Path, plan: dict, read) -> None:
    """Bind destination-scoped Voice IPFW to the ACTUAL single-engine argv.

    Voice STUN has its own table-scoped UDP divert rules. The ordinary
    tcp/udp-ports artifacts intentionally exclude Voice: adding wildcard
    STUN there would divert ALL UDP destinations. Before any IPFW mutation,
    prove each saved Voice profile occurs first and unchanged in both the
    merged traffic and the generated one-engine argument file.
    """
    from voice_traffic_merge import profile_tokens
    from voice_profile_compiler import parse_ports

    profiles = plan.get("profiles")
    capture = plan.get("capture")
    if not isinstance(profiles, list) or len(profiles) > len(SERVICES) or (
        not isinstance(capture, dict)
        or not isinstance(capture.get("voice"), list)
        or len(capture["voice"]) != len(profiles)
    ):
        raise IPFWAdapterError("invalid Voice profiles/capture in common release")
    traffic_bytes = read("traffic.conf")
    traffic = traffic_bytes.decode("utf-8")
    # The same staged merger approved the STUN profile ordering and
    # destination scopes. A later edit to the ordinary portion must not
    # bypass that collision proof by updating dvtws.args to match.
    source = plan.get("source")
    if not isinstance(source, dict) or (
        hashlib.sha256(traffic_bytes).hexdigest() != source.get("merged_sha256")
    ):
        raise IPFWAdapterError("common engine/IPFW traffic changed after STUN staging")
    argv = read("dvtws.args").decode("utf-8")
    if not argv.strip() or (not traffic.strip() and profiles):
        raise IPFWAdapterError("common engine argv differs from merged Voice traffic")
    policy_witness = release / "dvtws.args.global-policy.json"
    if policy_witness.exists() or policy_witness.is_symlink():
        # Stage 3: final argv no longer contains the unmodified traffic.conf
        # bytes: native exclusions occur at the END of EACH profile. Pin the
        # exact post-assembly candidate with a release-local digest, re-audit
        # global policy and retain the earlier Voice profile/order/capture
        # witness. Older releases have no marker and keep their original check.
        try:
            proof = json.loads(read("dvtws.args.global-policy.json"))
            if not isinstance(proof, dict) or set(proof) != {
                "schema", "argv_sha256", "profiles"
            } or proof["schema"] != 1 or proof["argv_sha256"] != (
                hashlib.sha256(argv.encode("utf-8")).hexdigest()
            ):
                raise IPFWAdapterError("common engine global exclusion witness changed")
            from global_exclusions import audit, segments
            if proof["profiles"] != len(segments(argv)):
                raise IPFWAdapterError("common engine global exclusion profile count changed")
            reference = "/usr/local/etc/zapret2/runtime-v2/managed"
            audit(
                argv,
                release / "managed/hostlist-exclude.txt",
                reference + "/hostlist-exclude.txt",
                release / "managed/ipset-exclude.txt",
                reference + "/ipset-exclude.txt",
                Path("/usr/local/etc/zapret2/runtime-v2"),
                release,
                Path("/usr/local/etc/zapret2"),
            )
            expected_rows = profile_tokens(traffic) if traffic.strip() else []
            effective_rows = profile_tokens(argv)
            if len(effective_rows) < len(expected_rows):
                raise IPFWAdapterError("common engine lost merged runtime profiles")
            for index, expected in enumerate(expected_rows):
                actual = effective_rows[index]
                offsets = [offset for offset in range(len(actual) - len(expected) + 1)
                           if actual[offset:offset + len(expected)] == expected]
                if not offsets or (index > 0 and offsets[0] != 0):
                    raise IPFWAdapterError("common engine argv differs from merged Voice traffic")
        except (ValueError, OSError, UnicodeError) as error:
            if isinstance(error, IPFWAdapterError):
                raise
            raise IPFWAdapterError("common engine global IPSET exclusion witness invalid") from error
    elif traffic not in argv:
        raise IPFWAdapterError("common engine argv differs from merged Voice traffic")
    # ipfw's divert port is a SOCKET target, distinct from the UDP service
    # selectors checked below. The single native engine must listen on the
    # EXACT socket into which all Voice and Strategies rules divert.
    divert = capture.get("divert_port")
    source = plan.get("source")
    if type(divert) is not int or not 1 <= divert <= 65535 or (
        not isinstance(source, dict)
        or capture.get("logical_wan") != source.get("logical_wan")
        or capture.get("wan") != source.get("resolved_wan")
    ):
        raise IPFWAdapterError("common Voice capture WAN/divert evidence differs")
    argv_tokens = argv.split()
    socket_tokens = [token for token in argv_tokens if token.startswith("--port=")]
    if not argv_tokens or argv_tokens[0] != f"--port={divert}" or (
        socket_tokens != [f"--port={divert}"]
    ):
        raise IPFWAdapterError("common engine divert socket differs from shared IPFW")
    tokens = profile_tokens(traffic) if traffic.strip() else []
    if len(tokens) < len(profiles):
        raise IPFWAdapterError("common engine lost Voice profiles")
    if len(tokens) == len(profiles):
        # A Voice-only (or no-action) candidate is valid only when the
        # staged ordinary artifact is genuinely blank and SHA-bound to the
        # same original shared release. Never infer emptiness from names.
        ordinary_bytes = read("traffic-user.conf")
        if ordinary_bytes.strip() or hashlib.sha256(ordinary_bytes).hexdigest() != source.get("ordinary_sha256"):
            raise IPFWAdapterError("missing ordinary Strategy after Voice profiles")
    for index, row in enumerate(profiles):
        if not isinstance(row, dict) or row.get("service") not in SERVICES or (
            row.get("enabled") is not True
            or not isinstance(row.get("profile_sha256"), str)
        ):
            raise IPFWAdapterError("untrusted Voice profile evidence")
        profile = tokens[index]
        service = row["service"]
        if index and SERVICES.index(service) <= SERVICES.index(profiles[index - 1]["service"]):
            raise IPFWAdapterError("out-of-order or duplicate Voice profile")
        if not profile or profile[0] != "--name=voice-" + service or (
            "--filter-l7=stun" not in profile
            or "--payload=stun" not in profile
            or ("--filter-l3=ipv4,ipv6" if source.get("ipset_manifest_sha256")
                else "--filter-l3=ipv4") not in profile
            or "--ipset=" + str(row.get("ipset_path", "")) not in profile
        ) or hashlib.sha256("\n".join(profile).encode("ascii")).hexdigest() != (
            row["profile_sha256"]
        ):
            raise IPFWAdapterError("Voice kernel capture differs from common engine profile")
        # The _83 identity/hash witness alone is insufficient: a coherent
        # replacement of the engine profile and its hash must NOT retain
        # stale IPFW UDP ports or destination tables from the capture plan.
        owned = capture["voice"][index]
        if not isinstance(owned, dict) or owned.get("service") != service or (
            row.get("ipset_path") !=
            f"/usr/local/etc/zapret2/runtime-v2/managed/ipset-{service}.txt"
            or row.get("wan") != capture.get("logical_wan")
            or row.get("ports") != owned.get("ports")
            or row.get("targets") != owned.get("destinations")
            or row.get("target_count") != owned.get("destination_count")
            or row.get("target_count") != len(owned.get("destinations", []))
        ):
            raise IPFWAdapterError("Voice engine/IPFW port or destination scope differs")
        udp = [item.partition("=")[2] for item in profile
               if item.startswith("--filter-udp=")]
        if len(udp) != 1:
            raise IPFWAdapterError("Voice engine must have one UDP selector")
        try:
            parsed = [list(port) for port in parse_ports(udp[0], service)]
        except ValueError as error:
            raise IPFWAdapterError("Voice engine contains untrusted UDP ports") from error
        if parsed != owned["ports"]:
            raise IPFWAdapterError("Voice engine/IPFW UDP selector differs")
    for other in tokens[len(profiles):]:
        if any(arg.startswith("--name=voice-") for arg in other):
            raise IPFWAdapterError("ordinary Strategies reuse a Voice profile identity")
    if argv.count("--name=voice-") != len(profiles):
        raise IPFWAdapterError("unowned or duplicated Voice profile in common engine argv")



def legacy_strategies_manifest(release: Path, target: dict, *, owner: int = 0) -> dict:
    """First common Apply: attest old ordinary Strategies IPFW, not an old PoC.

    The installed Strategies runtime has no voice-plan.json. Its IPFW owner is
    represented by the *old* divert port, TCP/UDP ports artifacts, and the
    existing physical WAN already bound to the new native capture. The exact
    kernel state is checked against this manifest before a rule is touched.
    This does not grant arbitrary numeric-range ownership or accept foreign
    Voice tables.
    """
    release = Path(release)
    if not release.is_absolute() or release.resolve() != release or not release.is_dir():
        raise IPFWAdapterError("legacy Strategies predecessor requires regular release")
    if release.stat().st_uid != owner or release.stat().st_mode & 0o022:
        raise IPFWAdapterError("unsafe legacy Strategies predecessor directory")
    if (release / "voice-plan.json").exists() or (release / "voice-plan.json").is_symlink():
        raise IPFWAdapterError("legacy Strategies predecessor must lack native Voice manifest")
    if not isinstance(target, dict):
        raise IPFWAdapterError("native target is required for legacy handoff")

    def read(name: str) -> str:
        path = release / name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != owner or \
                info.st_mode & 0o022 or info.st_nlink != 1 or \
                info.st_size > 1_048_576 or path.resolve() != path:
            raise IPFWAdapterError("unsafe legacy Strategies runtime artifact")
        return path.read_text(encoding="utf-8")

    tokens = read("dvtws.args").split()
    ports = [value[7:] for value in tokens if value.startswith("--port=")]
    if not tokens or not tokens[0].startswith("--port=") or len(ports) != 1 or \
            not ports[0].isdecimal() or any(
                token.startswith("--name=voice-") for token in tokens
            ):
        raise IPFWAdapterError("legacy predecessor cannot be a Voice or unknown engine")
    divert = int(ports[0])
    wan_names = {
        argv[-1] for argv in target.get("rules", {}).values()
        if isinstance(argv, list) and argv
    }
    if len(wan_names) != 1:
        raise IPFWAdapterError("cannot attest the common WAN for legacy predecessor")
    capture = {
        "schema": 1,
        "rule_base": target["rule_base"],
        "rule_max": target["rule_max"],
        "ordinary_rule_base": target["rule_base"],
        "divert_port": divert,
        "wan": next(iter(wan_names)),
        "voice": [],
    }
    # The existing Strategies firewall installer uses exactly these two
    # standard divert rules. No Voice table is owned by this predecessor.
    tcp = read("tcp-ports.txt").strip()
    udp = read("udp-ports.txt").strip()
    if not tcp and not udp:
        raise IPFWAdapterError("legacy Strategies predecessor cannot own zero ordinary rules")
    return prepare_desired(capture, tcp, udp)



def _verified_learning_rst_scope(learning, raw_args: bytes, tcp: str) -> str | None:
    """RST port feedback from an ALREADY-qualified original schema3 N map.

    Caller must first attest the original sealed FD9 learning map, full
    original argv and each (native_number, hostlist, inbox) via
    _valid_learning_active(). This helper only proves the TCP capture scope;
    it is not an independent authorization source or new IPFW rule type.
    The existing native RST manifest admits EXACTLY captured ordinary TCP
    ports. Partial coverage therefore refuses rather than broadening it.
    """
    from global_exclusions import segments
    from voice_profile_compiler import parse_ports
    if (not isinstance(learning, tuple) or not learning or
            not isinstance(raw_args, bytes) or not isinstance(tcp, str)):
        raise IPFWAdapterError("original_learning_RST_owner_required")
    try:
        profiles = segments(raw_args.decode("utf-8"))
        captured = set()
        for low, high in parse_ports(tcp, "ordinary TCP") if tcp else []:
            captured.update(range(low, high + 1))
        native_tcp = set()
        seen = set()
        for row in learning:
            if (not isinstance(row, tuple) or len(row) != 3 or
                    type(row[0]) is not int or row[0] in seen or
                    not 1 <= row[0] <= len(profiles) or
                    not isinstance(row[1], str) or
                    not isinstance(row[2], str)):
                raise IPFWAdapterError("unqualified native learning RST profile")
            seen.add(row[0])
            actual = profiles[row[0] - 1]
            selectors = [t.partition("=")[2] for t in actual
                         if t.startswith("--filter-tcp=")]
            if len(selectors) > 1:
                raise IPFWAdapterError("duplicate native learning TCP selector")
            if selectors:
                for low, high in parse_ports(selectors[0], "learning TCP"):
                    native_tcp.update(range(low, high + 1))
        if not native_tcp:
            return None  # UDP-only learning never authorizes an inbound RST rule.
        if native_tcp != captured:
            raise IPFWAdapterError("unqualified schema3 Auto RST TCP coverage")
        return tcp
    except (ValueError, UnicodeError, TypeError, IndexError) as exc:
        raise IPFWAdapterError("unqualified schema3 Auto RST TCP scope") from exc


def shared_release_manifest(release: Path) -> dict:
    """Derive ownership from one trusted common release, without a second ledger.

    The lifecycle supplies the previously installed release or its retained
    backup. Directory names alone do not prove live ownership: every kernel
    object is compared with this manifest before mutation.
    """
    release = Path(release)
    if not release.is_absolute() or release.resolve() != release or not release.is_dir():
        raise IPFWAdapterError("shared firewall requires a regular absolute release")
    if release.stat().st_mode & 0o022:
        raise IPFWAdapterError("shared release is writable by another user")

    def read(name: str) -> bytes:
        path = release / name
        info = path.lstat()
        maximum = MAX_MANIFEST_BYTES if name == "ipset-manifest.json" else 1_048_576
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or \
           info.st_uid != release.stat().st_uid or info.st_size > maximum or \
           path.resolve() != path:
            raise IPFWAdapterError("unsafe shared firewall artifact")
        return path.read_bytes()

    plan = json.loads(read("voice-plan.json"))
    if not isinstance(plan, dict) or plan.get("schema") != 1:
        raise IPFWAdapterError("unsupported shared release plan")
    _verify_shared_voice_engine(release, plan, read)
    tcp = read("tcp-ports.txt").decode("utf-8").strip()
    udp = read("udp-ports.txt").decode("utf-8").strip()
    # Never derive feedback capture from a GUI toggle or a bare native
    # option. The exact sealed generation map must attest the original
    # trailing no-action observer and SAME immutable engine argv.
    from auto_detect_owner import (
        _valid_map, _valid_learning_active, MAP_NAME, GenerationRefused,
    )
    raw_args = read("dvtws.args")
    generation_file = release / MAP_NAME
    observer_tcp = None
    if generation_file.exists() or generation_file.is_symlink():
        raw_map = read(MAP_NAME)
        try:
            metadata = json.loads(raw_map)
            if (not isinstance(metadata, dict) or
                    type(metadata.get("schema")) is not int):
                raise GenerationRefused("invalid_autodetect_map_for_firewall")
            owner = {"id": metadata.get("generation"),
                     "candidate": metadata.get("owner_candidate_sha256")}
            if metadata["schema"] == 2:
                # Unchanged original schema2 single trailing observer.
                _valid_map(raw_map, owner, raw_args)
                from global_exclusions import segments
                observer = segments(raw_args.decode("utf-8"))[-1]
                selectors = [item.partition("=")[2] for item in observer
                             if item.startswith("--filter-tcp=")]
                if selectors != [tcp] or "--filter-l7=http,tls" not in observer or not tcp:
                    raise GenerationRefused("auto_TCP_scope_not_sealed_in_manifest")
                observer_tcp = tcp
            elif metadata["schema"] == 3:
                # Two-tier original schema3 contains per-profile native-N
                # sources, NOT the schema2 trailing TCP observer. Bind the
                # complete original/final argv and origin map before deriving
                # *any* RST rule from its authenticated TCP learning clones.
                from auto_detect_origin_map import ORIGIN_FILE
                original = read("dvtws.original.args")
                source = json.loads(read(ORIGIN_FILE))
                learning = _valid_learning_active(
                    raw_map, owner, source, original, raw_args)
                observer_tcp = _verified_learning_rst_scope(
                    learning, raw_args, tcp)
            else:
                raise GenerationRefused("unknown_native_auto_firewall_schema")
        except (GenerationRefused, IPFWAdapterError, RuntimeError,
                ValueError, TypeError, UnicodeError, IndexError) as error:
            raise IPFWAdapterError("unqualified native Auto RST firewall scope") from error
    elif any(token.startswith("--hostlist-auto=")
             for token in raw_args.decode("utf-8").split()):
        raise IPFWAdapterError("native auto capture lacks sealed generation")
    manifest = prepare_desired(plan.get("capture"), tcp, udp,
                               auto_rst_tcp=observer_tcp)
    source = plan.get("source")
    if not isinstance(source, dict):
        raise IPFWAdapterError("missing shared Voice staging evidence")
    # New Stage 4 releases seal the exact prepared six-list manifest. An
    # older Stage 3 release has no seal; its unchanged IPv4 capture witness
    # remains valid during the staged upgrade/rollback transition.
    if source.get("ipset_manifest_sha256") is not None:
        manifest_digest = source["ipset_manifest_sha256"]
        if (not isinstance(manifest_digest, str) or
                not re.fullmatch(r"[a-f0-9]{64}", manifest_digest) or
                hashlib.sha256(read("ipset-manifest.json")).hexdigest() != manifest_digest):
            raise IPFWAdapterError("prepared Voice IPSET manifest changed after staging")
    hashes = source.get("ipset_sha256", {})
    ordinary_hashes = source.get("ordinary_scope_ipset_sha256")
    if not isinstance(ordinary_hashes, dict) or any(
        name not in SERVICES or not isinstance(digest, str) or
        not re.fullmatch(r"[a-f0-9]{64}", digest)
        for name, digest in ordinary_hashes.items()
    ):
        raise IPFWAdapterError("untrusted ordinary STUN IPSET scope fingerprints")
    # Ordinary Strategies can use a managed IPSET even when its corresponding
    # Voice checkbox is OFF. The stage collision proof is valid only while
    # ALL of those candidate managed lists retain exactly their staged bytes.
    # The existing read() enforces regular files, owner, mode and size.
    for service, digest in ordinary_hashes.items():
        raw = read(f"managed/ipset-{service}.txt")
        if hashlib.sha256(raw).hexdigest() != digest:
            raise IPFWAdapterError("ordinary STUN managed IPSET changed after staging")
    for service in SERVICES:
        table = TABLE_PREFIX + service
        if table not in manifest["tables"]:
            continue
        raw = read(f"managed/ipset-{service}.txt")
        if raw.decode("utf-8") != "".join(value + "\n" for value in manifest["tables"][table]) or \
           hashlib.sha256(raw).hexdigest() != hashes.get(service):
            raise IPFWAdapterError("shared capture differs from managed IPSET")
    return manifest


def shared_firewall_action(adapter, action: str, previous: dict, desired: dict) -> None:
    """Common lifecycle's reversible firewall boundary; caller holds FD9.

    Install retains table snapshots until the whole runtime commits. A
    launcher/Config failure calls rollback before commit. Stop uses an empty
    desired manifest with the same rule interval. No Config, process, runtime
    writer or independent persistent operation is created here.
    """
    actions = {"install": apply_transaction, "rollback": rollback_uncommitted,
               "commit": cleanup_committed, "verify": verify_prior_state}
    if action == "verify-cleanup":
        # Read-only exact snapshot of partial post-COMMIT IPFW cleanup.
        # Missing stage tables are permitted, but any surviving stage
        # must match the sealed previous state. No foreign rule/table.
        from voice_firewall_transaction import plan_postcommit_cleanup
        plan_postcommit_cleanup(adapter, previous, desired)
    elif action == "verify-staged":
        # The new rules are installed but old IPSET contents MUST survive in
        # stage tables until the native Config save succeeds. Final verify
        # intentionally rejects these uncommitted rollback artifacts.
        verify_staged_state(adapter, previous, desired)
    elif action == "verify":
        actions[action](adapter, desired, desired)
    elif action in actions:
        actions[action](adapter, previous, desired)
    else:
        raise IPFWAdapterError("unknown shared firewall action")


def main(argv: list[str]) -> int:
    if len(argv) != 5 or argv[1] != "shared" or argv[2] not in {
        "install", "rollback", "commit", "verify", "verify-staged", "verify-cleanup",
        "verify-legacy",
    }:
        print("usage: voice_ipfw_adapter.py shared ACTION PREVIOUS_RELEASE DESIRED_RELEASE",
              file=sys.stderr)
        return 64
    try:
        require_lifecycle_lock()
        for argument in argv[3:]:
            if argument != "-" and Path(argument).stat().st_uid != 0:
                raise IPFWAdapterError("shared firewall requires root-owned releases")
        # An existing ordinary Strategies owner may be a legacy manifest
        # without voice-plan.json. The OTHER side of the transaction MUST be
        # a trusted native release (including rollback verification). Never
        # infer legacy ownership from an empty range or numeric prefix alone.
        prior_path = None if argv[3] == "-" else Path(argv[3])
        wanted_path = None if argv[4] == "-" else Path(argv[4])
        prior_legacy = prior_path is not None and not (
            prior_path / "voice-plan.json"
        ).is_file()
        wanted_legacy = wanted_path is not None and not (
            wanted_path / "voice-plan.json"
        ).is_file()
        if prior_legacy and wanted_legacy:
            raise IPFWAdapterError("legacy handoff has no native trusted reference")
        if prior_legacy and (wanted_path is None or argv[2] not in {
            "verify-legacy", "install", "rollback", "commit", "verify-staged",
            "verify-cleanup",
        }):
            raise IPFWAdapterError("unsupported legacy Strategies predecessor")
        if wanted_legacy and (prior_path is None or argv[2] != "verify"):
            raise IPFWAdapterError("unsupported legacy Strategies restore witness")
        native_wanted = (
            shared_release_manifest(wanted_path)
            if wanted_path is not None and not wanted_legacy else None
        )
        native_prior = (
            shared_release_manifest(prior_path)
            if prior_path is not None and not prior_legacy else None
        )
        previous = (
            legacy_strategies_manifest(prior_path, native_wanted)
            if prior_legacy else native_prior
        )
        desired = (
            legacy_strategies_manifest(wanted_path, native_prior)
            if wanted_legacy else native_wanted
        )
        reference = native_wanted if native_wanted is not None else native_prior
        if reference is None:
            raise IPFWAdapterError("shared firewall requires a native release")
        empty = {"rule_base": reference["rule_base"], "rule_max": reference["rule_max"],
                 "rules": {}, "tables": {}}
        previous = empty if previous is None else previous
        desired = empty if desired is None else desired
        # Old committed releases may seal 19000..19010, while the new
        # release seals 19000..19099. Attest the exact union before touching
        # IPFW, even for a downgrade/rollback into the older sealed owner.
        first, last = checked_transition_range(None, previous, desired)
        adapter = FreeBSDIPFWAdapter(first, last,
                                     allow_mutations=argv[2] in {"install", "rollback", "commit"})
        if argv[2] == "verify-legacy":
            # `_14` used undefined `legacy` here, unconditionally failing
            # the real CLI even though helper-only unit tests passed.
            if not prior_legacy:
                raise IPFWAdapterError("legacy preflight cannot adopt a native release")
            shared_firewall_action(adapter, "verify", previous, previous)
        else:
            try:
                shared_firewall_action(adapter, argv[2], previous, desired)
            except VoiceFirewallError:
                # The original SAVE_ONLY preflight and native stopped
                # observer already admit a proved absent IPFW kernel.
                # Apply's final empty verification must use the SAME proof,
                # not unconditionally fail on ENOPROTOOPT after installing
                # a tree. Only read-only verify of an explicitly empty
                # desired image qualifies; no write, nonempty or legacy
                # path can acquire this fallback.
                if (argv[2] != "verify" or wanted_path is not None or
                        native_prior is None or prior_legacy):
                    raise
                from voice_live_inspect import _ipfw_kernel_confirmed_absent
                if not _ipfw_kernel_confirmed_absent():
                    raise
                require_lifecycle_lock()
    except Exception as error:
        # The original reversible install must have verified rollback.
        # Foreign owners, preflight failures and partial restoration never
        # receive a specific IPFW_ATTACH_FAILED receipt.
        if (type(error) is VoiceFirewallError and
                str(error) == "Voice IPFW activation failed; previous owned state restored" and
                isinstance(error.__cause__, IPFWRuleAddRejected)):
            marker = "ipfw-attach-failure=rule-add-rejected"
            code = error.__cause__.stderr_code
            if type(code) is str and code in IPFW_ADD_STDERR_EXCERPTS:
                marker += ":stderr=" + code
            print(marker)
            print("ERROR: IPFW_ATTACH_FAILED", file=sys.stderr)
            return 1
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
