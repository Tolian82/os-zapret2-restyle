#!/usr/bin/env python3
"""Offline integration: staged Voice + actual production shell argv generator.

No dvtws2, IPFW or OPNsense instance is executed. This test exercises the
actual generator.sh assembly order against a staged single-engine Voice +
ordinary Strategies candidate and compiles the matching guarded IPFW plan.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "src/opnsense/scripts/OPNsense/Zapret/backend"
sys.path.insert(0, str(BACKEND))
def load(name):
    spec = importlib.util.spec_from_file_location(name, BACKEND / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
stage = load("voice_release_stage")
firewall = load("voice_firewall_transaction")
from voice_ipfw_adapter import shared_release_manifest, IPFWAdapterError
fixtures_spec = importlib.util.spec_from_file_location(
    "voice_release_stage_fixture", ROOT / "scripts/test-voice-release-stage.py"
)
fixtures = importlib.util.module_from_spec(fixtures_spec)
fixtures_spec.loader.exec_module(fixtures)

ACTIVE_ROOT = Path("/usr/local/etc/zapret2/runtime-v2")
ORDINARY = (
    "--filter-tcp=443\n--filter-l7=tls\n--new\n"
    "--filter-udp=596-599\n--filter-l7=unknown\n--payload=unknown\n"
)

def generate_native_argv(folder: Path, traffic: str) -> str:
    """Invoke repository's real generator.sh via POSIX sh, no shell arguments from users."""
    folder.mkdir(parents=True, exist_ok=True)
    trafficfile = folder / "traffic.conf"
    extrafile = folder / "extra.conf"
    blobsfile = folder / "blob-args.conf"
    excludefile = folder / "exclude.conf"
    outputfile = folder / "dvtws.args"
    trafficfile.write_text(traffic, encoding="utf-8")
    for f in (extrafile, blobsfile, excludefile):
        f.write_text("", encoding="utf-8")
    luas = []
    for i in range(3):
        p = folder / f"lib-{i}.lua"
        p.write_text("-- fake initializer for argv assembly test\n", encoding="utf-8")
        luas.append(str(p))
    cmd = [
        "/bin/sh", "-c",
        '. "$1"; . "$2"; shift 2; generator_build_args "$@"',
        "native-generator-test",
        str(BACKEND / "common.sh"), str(BACKEND / "generator.sh"),
        str(outputfile), "989", str(trafficfile),
        str(extrafile), str(blobsfile), str(excludefile), *luas,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode:
        raise AssertionError("real generator.sh rejected candidate: " + result.stderr)
    return outputfile.read_text(encoding="utf-8")


def extract_real_ordinary_ports(folder: Path, ordinary: str) -> tuple[str, str]:
    """Use production ports.sh, never infer ports from merged Voice filters."""
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / "ordinary.conf"
    tcp = folder / "ordinary.tcp"
    udp = folder / "ordinary.udp"
    source.write_text(ordinary, encoding="utf-8")
    command = [
        "/bin/sh", "-c",
        '. "$1"; . "$2"; shift 2; ports_extract_file "$@"',
        "native-ports-test", str(BACKEND / "common.sh"),
        str(BACKEND / "ports.sh"), str(source), str(tcp), str(udp),
    ]
    response = subprocess.run(command, capture_output=True, text=True, check=False)
    if response.returncode:
        raise AssertionError("production ordinary ports extractor failed: " + response.stderr)
    return tcp.read_text(encoding="utf-8").strip(), udp.read_text(encoding="utf-8").strip()


class GeneratorInteropTests(unittest.TestCase):
    def compile(self, root: Path, *, enabled: bool, ordinary: str = ORDINARY) -> dict:
        xml, managed = fixtures.write_fixture(root, fixtures.fixture(enabled))
        traffic = root / "ordinary.resolved.conf"
        traffic.write_text(ordinary, encoding="utf-8")
        return stage.compile_bundle(
            xml, managed, ACTIVE_ROOT, "vtnet1",
            19000, 19010, 989, traffic,
        )

    def test_voice_enabled_and_ordinary_preserve_single_dvtws2_argv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = self.compile(root, enabled=True)
            full = generate_native_argv(root / "builder", bundle["traffic.conf"])
            self.assertEqual(1, full.count("--port=989\n"))
            self.assertEqual(3, full.count("--lua-init=@"))
            self.assertEqual(1, full.count("--name=voice-telegram\n"))
            self.assertLess(full.index("--name=voice-telegram"), full.index("--filter-tcp=443"))
            self.assertIn(ORDINARY, full)
            self.assertEqual(ORDINARY, bundle["traffic.conf"][-len(ORDINARY):])
            self.assertNotIn("--name=telegram-voice-poc", full)
            meta = json.loads(bundle["metadata.json"])
            self.assertFalse(meta["activation_authorized"])
            self.assertEqual(1, meta["profile_count"])
            plan = json.loads(bundle["capture-plan.json"])
            tcp, udp = extract_real_ordinary_ports(root / "port-extractor", ORDINARY)
            self.assertEqual(("443", "596-599"), (tcp, udp))
            desired = firewall.prepare_desired(plan, tcp, udp)
            self.assertEqual([19000, 19001, 19002], sorted(desired["rules"]))
            self.assertEqual("table(zapret2_voice_telegram)", desired["rules"][19000][6])
            self.assertEqual("tcp", desired["rules"][19001][2])
            self.assertEqual("udp", desired["rules"][19002][2])
            self.assertEqual({"zapret2_voice_telegram": ["91.108.0.0/16", "91.108.13.10"]},
                             desired["tables"])

    def test_all_voice_off_preserves_ordinary_bytes_and_engine_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = self.compile(root, enabled=False)
            self.assertEqual(ORDINARY, bundle["traffic.conf"])
            full = generate_native_argv(root / "builder", bundle["traffic.conf"])
            self.assertNotIn("--name=voice-", full)
            self.assertIn(ORDINARY, full)
            self.assertEqual(1, full.count("--port=989\n"))
            plan = json.loads(bundle["capture-plan.json"])
            tcp, udp = extract_real_ordinary_ports(root / "port-extractor", ORDINARY)
            self.assertEqual(("443", "596-599"), (tcp, udp))
            desired = firewall.prepare_desired(plan, tcp, udp)
            self.assertEqual([19000, 19001], sorted(desired["rules"]))
            self.assertEqual({}, desired["tables"])

    def test_native_common_release_rechecks_all_stun_ipsets_and_merged_argv(self):
        # Exercise the real shared-candidate layout, not the private
        # voice-native-candidate directory used by handoff_preflight.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            xml, managed = fixtures.write_fixture(root, fixtures.fixture(True))
            (managed / "ipset-discord.txt").write_text(
                "198.51.100.0/24\n", encoding="utf-8")
            ordinary = (
                "--filter-tcp=443\n--filter-l7=tls\n--new\n"
                "--filter-udp=3478\n--filter-l7=stun\n"
                "--payload=stun\n"
                "--ipset=/usr/local/etc/zapret2/runtime-v2/managed/ipset-discord.txt\n"
            )
            ordinary_file = root / "ordinary.conf"
            ordinary_file.write_text(ordinary, encoding="utf-8")
            bundle = stage.compile_bundle(
                xml, managed, ACTIVE_ROOT, "vtnet1", 19000, 19010, 989,
                ordinary_file, expected_logical_wan="WAN",
            )
            release = root / "release"
            release.mkdir()
            (release / "ipset-manifest.json").write_bytes((root / "ipset-manifest.json").read_bytes())
            managed_release = release / "managed"
            managed_release.mkdir()
            for name in ("telegram", "discord", "x", "sip", "custom", "exclude"):
                src = managed / f"ipset-{name}.txt"
                (managed_release / src.name).write_bytes(src.read_bytes())
            stage.stage_common_runtime(release, ACTIVE_ROOT, bundle)
            args = generate_native_argv(root / "generator", bundle["traffic.conf"])
            (release / "dvtws.args").write_text(args, encoding="utf-8")
            tcp, udp = extract_real_ordinary_ports(root / "ports", ordinary)
            (release / "tcp-ports.txt").write_text(tcp + "\n", encoding="utf-8")
            (release / "udp-ports.txt").write_text(udp + "\n", encoding="utf-8")
            manifest = shared_release_manifest(release)
            self.assertEqual({"zapret2_voice_telegram"}, set(manifest["tables"]))
            self.assertEqual([19000, 19001, 19002], sorted(manifest["rules"]))
            # This list has no Voice Discord IPFW table, but still controls
            # whether an ordinary STUN filter can preempt Voice Telegram.
            discord = managed_release / "ipset-discord.txt"
            discord.write_text("91.108.13.10\n", encoding="utf-8")
            with self.assertRaisesRegex(IPFWAdapterError, "ordinary STUN managed IPSET"):
                shared_release_manifest(release)
            discord.write_text("198.51.100.0/24\n", encoding="utf-8")
            self.assertEqual(manifest, shared_release_manifest(release))
            # Ordinary traffic changed after scope collision approval, even
            # if someone coherently changes the generated dvtws.args too.
            altered = bundle["traffic.conf"].replace(
                "--filter-udp=3478", "--filter-udp=*")
            (release / "traffic.conf").write_text(altered, encoding="utf-8")
            (release / "dvtws.args").write_text(
                generate_native_argv(root / "changed-generator", altered),
                encoding="utf-8")
            with self.assertRaisesRegex(IPFWAdapterError, "traffic changed"):
                shared_release_manifest(release)

    def test_large_inactive_ipset_manifest_through_original_common_build(self):
        # G06: an accepted large OFF draft must not break the next ordinary
        # Apply at blobs, final exclusions or the original firewall witness.
        import hashlib
        import xml.etree.ElementTree as ET
        from ipset_policy import LISTS, MAX_MANIFEST_BYTES, batch
        from global_exclusions import ExclusionError, attest_manifest, main as apply_exclusions

        for maximum in (False, True):
            with self.subTest(maximum=maximum), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                release = root / "release"
                managed = release / "managed"
                managed.mkdir(parents=True)
                inputs = root / "inputs"
                inputs.mkdir()
                model = fixtures.fixture(False)
                hosts = model.find("./OPNsense/Zapret/hostlist")
                values = {}
                for index, name in enumerate(LISTS):
                    if maximum or name == "discord":
                        count = 4096 if maximum else 3000
                        seed = 0x5a5a + index if maximum else 0x5a5a
                        value = "".join(f"2001:db8:{seed:x}:{i:x}:1234:5678:9abc:def0\n"
                                        for i in range(0x1000, 0x1000 + count))
                    else:
                        value = ""
                    values[name] = value
                    (inputs / f"{name}.txt").write_text(value)
                    field = "excludeipset" if name == "exclude" else name + "ips"
                    item = hosts.find(field)
                    if item is None:
                        item = ET.SubElement(hosts, field)
                    item.text = value
                xml = root / "candidate.xml"
                ET.ElementTree(model).write(xml, encoding="utf-8")
                manifest_file = release / "ipset-manifest.json"
                batch(inputs, managed, manifest_file)
                size = manifest_file.stat().st_size
                self.assertGreater(size, 1_048_576 if maximum else 65536)
                self.assertLessEqual(size, MAX_MANIFEST_BYTES)
                before = manifest_file.read_bytes()
                ordinary = "--filter-tcp=443\n--filter-l7=tls\n"
                ordinary_file = release / "traffic-user.conf"
                ordinary_file.write_text(ordinary)
                bundle = stage.compile_bundle(xml, managed, ACTIVE_ROOT, "vtnet1",
                                              19000, 19099, 989, ordinary_file,
                                              expected_logical_wan="WAN")
                stage.stage_common_runtime(release, ACTIVE_ROOT, bundle)
                self.assertEqual([], json.loads((release / "voice-plan.json").read_text())["profiles"])
                domain = managed / "hostlist-exclude.txt"
                domain.write_text("")
                ipset = managed / "ipset-exclude.txt"
                args = release / "dvtws.args"
                args.write_text(generate_native_argv(root / "generator", bundle["traffic.conf"]))
                (release / "tcp-ports.txt").write_text("443\n")
                (release / "udp-ports.txt").write_text("")
                self.assertEqual(0, apply_exclusions(["apply", str(args), str(domain),
                    str(ACTIVE_ROOT / "managed/hostlist-exclude.txt"), str(ipset),
                    str(ACTIVE_ROOT / "managed/ipset-exclude.txt"), str(ACTIVE_ROOT),
                    str(release), str(ACTIVE_ROOT.parent)]))
                actual = shared_release_manifest(release)
                self.assertEqual({}, actual["tables"])
                self.assertEqual([19000], sorted(actual["rules"]))
                self.assertEqual(before, manifest_file.read_bytes())
                self.assertEqual(values["discord"], (managed / "ipset-discord.txt").read_text())
                self.assertEqual(hashlib.sha256(before).hexdigest(),
                    json.loads((release / "voice-plan.json").read_text())["source"]["ipset_manifest_sha256"])
                print(f"LARGE_IPSET_MANIFEST_BYTES={size}")
                # Digest-bound witness must still refuse post-build changes.
                manifest_file.write_bytes(before + b" ")
                with self.assertRaises(IPFWAdapterError):
                    shared_release_manifest(release)
                # The derived bound is finite, not an unlimited JSON reader.
                manifest_file.write_bytes(before + b" " * (MAX_MANIFEST_BYTES - size + 1))
                with self.assertRaisesRegex(stage.VoiceStageError, "manifest is missing or unsafe"):
                    stage.compile_bundle(xml, managed, ACTIVE_ROOT, "vtnet1",
                                         19000, 19099, 989, ordinary_file)
                with self.assertRaisesRegex(ExclusionError, "unsafe prepared IPSET manifest"):
                    attest_manifest(release, ipset)
                with self.assertRaises(IPFWAdapterError):
                    shared_release_manifest(release)

    def test_old_poc_or_ordinary_stun_conflict_fails_before_generator(self):
        with tempfile.TemporaryDirectory() as tmp:
            for number, bad in enumerate((
                "--name=telegram-voice-poc\n" + ORDINARY,
                "--filter-udp=*\n--filter-l7=stun\n--payload=stun\n",
            )):
                root = Path(tmp) / str(number)
                root.mkdir()
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        self.compile(root, enabled=True, ordinary=bad)
                    self.assertFalse((root / "builder").exists())

if __name__ == "__main__":
    unittest.main(verbosity=2)
