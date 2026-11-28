#!/usr/bin/env python3
"""Simulate Voice IPFW transaction failure injection without touching kernel."""
import importlib.util
from pathlib import Path
import sys
import unittest
from copy import deepcopy

BACKEND = Path(__file__).resolve().parent.parent / "src/opnsense/scripts/OPNsense/Zapret/backend"
def load(name):
    spec = importlib.util.spec_from_file_location(name, BACKEND / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

sys.path.insert(0, str(BACKEND))
transaction = load("voice_firewall_transaction")
from voice_ipfw_adapter import shared_firewall_action, IPFWAdapterError
from voice_firewall_transaction import VoiceFirewallError as AdapterFirewallError
capture = load("voice_capture_plan")
compiler = load("voice_profile_compiler")
MANAGED = Path("/usr/local/etc/zapret2/runtime-v2/managed")
ARGS = "--filter-udp=*\n--filter-l7=stun\n--payload=stun"

class FakeIPFW:
    def __init__(self, rules=None, tables=None, failure=None):
        self.rules = deepcopy(rules or {})
        self.tables = deepcopy(tables or {})
        self.failure = failure
        self.failed = False
        self.ops = []
    def _try(self, op):
        self.ops.append(op)
        if op == self.failure and not self.failed:
            self.failed = True
            raise OSError(f"simulated failure: {op}")
    def list_rules(self, first, last):
        return {number: deepcopy(argv) for number, argv in self.rules.items() if first <= number <= last}
    def get_table(self, name):
        return deepcopy(self.tables.get(name))
    def create_table(self, name):
        self._try("create_table")
        if name in self.tables:
            raise OSError("IPFW table already exists")
        self.tables[name] = []
    def destroy_table(self, name):
        self._try("destroy_table")
        self.tables.pop(name, None)
    def add_table_entry(self, name, value):
        self._try("add_table_entry")
        self.tables[name].append(value)
    def swap_tables(self, active, stage):
        self._try("swap_tables")
        self.tables[active], self.tables[stage] = self.tables[stage], self.tables[active]
    def delete_rule(self, number):
        self._try("delete_rule")
        self.rules.pop(number, None)
    def add_rule(self, number, argv):
        self._try("add_rule")
        if number in self.rules:
            raise OSError("rule number collision")
        self.rules[number] = deepcopy(argv)

def fixture(*services, tcp="443", udp="596-599", auto_rst=False,
            maximum=19010):
    data = {
        "strategy_wan":"WAN", "voice_wan":"",
        "services":{s:{"enabled":False,"args":"","ips":""} for s in compiler.SERVICES}
    }
    for name, ips in services:
        data["services"][name] = {"enabled":True,"args":ARGS,"ips":ips}
    _, profile = compiler.compile_candidate(data, MANAGED)
    plan = capture.compile_capture_plan(profile, 19000, maximum, 989, physical_wan="vtnet1")
    return transaction.prepare_desired(
        plan, tcp, udp, auto_rst_tcp=tcp if auto_rst else None)

class VoiceFirewallTransactionTests(unittest.TestCase):
    def test_original_stop_cleanup_exact_prefix_replay(self):
        old = fixture(("telegram", "1.2.3.4"), ("discord", "2.3.4.5"),
                      auto_rst=True, maximum=19099)
        numbers = sorted(old["rules"])
        self.assertGreater(len(numbers), 1)
        foreign = {19132: ["allow", "ip", "from", "any", "to", "any"],
                   19139: ["allow", "ip", "from", "any", "to", "any"],
                   19140: ["allow", "ip", "from", "any", "to", "any"],
                   65534: ["allow", "ip", "from", "any", "to", "any"]}
        for cut in range(len(numbers) + 1):
            with self.subTest(cut=cut):
                rules = {n: old["rules"][n] for n in numbers[cut:]}
                live = FakeIPFW({**rules, **foreign}, old["tables"])
                transaction.plan_original_stop_cleanup(live, old)
                self.assertEqual(live.ops, [])
                transaction.resume_original_stop_cleanup(live, old)
                self.assertEqual(live.rules, foreign)
                self.assertEqual(live.tables, {})
                transaction.resume_original_stop_cleanup(live, old)
                self.assertEqual(live.rules, foreign)
        # Crash after first obsolete table removal.
        tables = dict(old["tables"])
        del tables["zapret2_voice_telegram"]
        live = FakeIPFW(foreign, tables)
        transaction.resume_original_stop_cleanup(live, old)
        self.assertEqual((live.rules, live.tables), (foreign, {}))
        # Foreign objects, skipped rule, missing active table, non-prefix
        # table deletion: no mutation whatsoever.
        cases = [
            FakeIPFW({n: old["rules"][n] for n in numbers[:-1]}, old["tables"]),
            FakeIPFW({**old["rules"], 19098: ["deny", "ip"]}, old["tables"]),
            FakeIPFW(old["rules"], tables),
            FakeIPFW({}, {"zapret2_voice_telegram": old["tables"]["zapret2_voice_telegram"]}),
            FakeIPFW({}, {**old["tables"], "zapret2_voice_custom_stage": []}),
        ]
        for live in cases:
            before = (deepcopy(live.rules), deepcopy(live.tables))
            with self.assertRaises(transaction.VoiceFirewallError):
                transaction.resume_original_stop_cleanup(live, old)
            self.assertEqual((live.rules, live.tables), before)
            self.assertEqual(live.ops, [])

    def test_sealed_19010_to_19099_upgrade_and_rollback_no_foreign_sweep(self):
        # Only the explicitly approved old/new range pair is eligible.
        # The preflight reads the WHOLE new allocation, rejecting unexpected
        # occupied numbers before any IPFW mutation, without a new owner scan.
        old = fixture(tcp="443", udp="", maximum=19010)
        new = fixture(tcp="443", udp="", maximum=19099)
        live = FakeIPFW(old["rules"], old["tables"])
        shared_firewall_action(live, "install", old, new)
        shared_firewall_action(live, "verify-staged", old, new)
        shared_firewall_action(live, "commit", old, new)
        shared_firewall_action(live, "verify", new, new)
        self.assertEqual(live.rules, new["rules"])

        # Reverse transition (explicit rollback/downgrade) must be accounted.
        shared_firewall_action(live, "install", new, old)
        shared_firewall_action(live, "commit", new, old)
        shared_firewall_action(live, "verify", old, old)
        self.assertEqual(live.rules, old["rules"])

        interrupted = FakeIPFW(old["rules"], old["tables"])
        shared_firewall_action(interrupted, "install", old, new)
        shared_firewall_action(interrupted, "rollback", old, new)
        self.assertEqual(interrupted.rules, old["rules"])

        stray = FakeIPFW({**old["rules"], 19050: ["deny", "ip",
                            "from", "any", "to", "any"]}, old["tables"])
        with self.assertRaisesRegex(AdapterFirewallError,
                                     "foreign or modified rules"):
            shared_firewall_action(stray, "install", old, new)
        self.assertEqual(stray.ops, [])

        illegal = fixture(tcp="443", udp="", maximum=19098)
        with self.assertRaisesRegex(AdapterFirewallError,
                                     "unapproved IPFW number range"):
            shared_firewall_action(FakeIPFW(old["rules"], old["tables"]),
                                   "install", old, illegal)

    def test_legacy_and_opnsense_tail_rules_survive_upgrade_and_stop(self):
        # IPFW 65534 may be the old Zapret2 allow fallback OR the native
        # OPNsense deny rule. Equal number/expression is not ownership proof.
        old = fixture(tcp="443", udp="", maximum=19010)
        new = fixture(tcp="443", udp="", maximum=19099)
        empty = fixture(tcp="", udp="", maximum=19099)
        for tail in (
            {65534: ["allow", "ip", "from", "any", "to", "any"],
             65535: ["deny", "ip", "from", "any", "to", "any"]},
            {65533: ["pass", "ip", "from", "any", "to", "any"],
             65534: ["deny", "all", "from", "any", "to", "any"],
             65535: ["allow", "ip", "from", "any", "to", "any"]},
        ):
            with self.subTest(tail=tail):
                live = FakeIPFW({**old["rules"], **tail}, old["tables"])
                shared_firewall_action(live, "install", old, new)
                shared_firewall_action(live, "verify-staged", old, new)
                shared_firewall_action(live, "commit", old, new)
                shared_firewall_action(live, "verify", new, new)
                for number, expected in tail.items():
                    self.assertEqual(live.rules[number], expected)
                shared_firewall_action(live, "install", new, empty)
                shared_firewall_action(live, "verify-staged", new, empty)
                shared_firewall_action(live, "commit", new, empty)
                shared_firewall_action(live, "verify", empty, empty)
                self.assertEqual(live.rules, tail)

    def test_only_native_auto_adds_owned_inbound_rst_without_touching_ordinary(self):
        prior = fixture()
        active = fixture(auto_rst=True)
        number = max(active["rules"])
        self.assertEqual(number, max(prior["rules"]) + 1)
        self.assertEqual(active["rules"][number], [
            "divert", "989", "tcp", "from", "any", "443", "to",
            "any", "tcpflags", "rst", "in", "not", "diverted",
            "recv", "vtnet1"])
        for key in prior["rules"]:
            self.assertEqual(prior["rules"][key], active["rules"][key])
        self.assertNotIn(number, prior["rules"])
        live = FakeIPFW(prior["rules"], prior["tables"])
        for before, after in ((prior, active), (active, prior)):
            shared_firewall_action(live, "install", before, after)
            shared_firewall_action(live, "verify-staged", before, after)
            shared_firewall_action(live, "commit", before, after)
            shared_firewall_action(live, "verify", before, after)
        self.assertEqual(live.rules, prior["rules"])
        self.assertEqual(live.tables, prior["tables"])
        voice = fixture(("telegram", "91.108.13.10"), auto_rst=True)
        self.assertEqual(voice["rules"][max(voice["rules"])][9:11], ["rst", "in"])
        with self.assertRaisesRegex(transaction.VoiceFirewallError, "scope"):
            transaction.prepare_desired(
                {"schema": 1, "rule_base": 19000, "rule_max": 19010,
                 "ordinary_rule_base": 19000, "divert_port": 989,
                 "wan": "vtnet1", "voice": []},
                "443", "", auto_rst_tcp="80")

    def test_zero_ordinary_rules_preserve_voice_and_foreign_ipfw(self):
        # The shared manifest, not an ordinary wildcard rule, owns Voice-only.
        voice = fixture(("telegram", "91.108.13.10"), tcp="", udp="")
        combined = fixture(("telegram", "91.108.13.10"))
        idle = fixture(tcp="", udp="")
        self.assertEqual([19000], sorted(voice["rules"]))
        self.assertEqual([], sorted(idle["rules"]))
        self.assertEqual({}, idle["tables"])
        self.assertEqual([19000, 19001, 19002], sorted(combined["rules"]))
        empty = {"rule_base": 19000, "rule_max": 19010, "rules": {}, "tables": {}}
        foreign = {18500: ["allow", "ip", "from", "any", "to", "any"]}
        adapter = FakeIPFW(foreign)
        for previous, desired in ((empty, voice), (voice, combined),
                                  (combined, voice), (voice, idle)):
            shared_firewall_action(adapter, "install", previous, desired)
            shared_firewall_action(adapter, "verify-staged", previous, desired)
            shared_firewall_action(adapter, "commit", previous, desired)
            shared_firewall_action(adapter, "verify", previous, desired)
        self.assertEqual(foreign, adapter.rules)
        self.assertEqual({}, adapter.tables)

    def test_common_precommit_ipfw_attestation_requires_original_stage(self):
        previous = fixture(("telegram", "91.108.0.0/16"))
        desired = fixture(("telegram", "91.108.13.10"))
        live = FakeIPFW(previous["rules"], previous["tables"])
        shared_firewall_action(live, "install", previous, desired)
        with self.assertRaisesRegex(AdapterFirewallError, "stage"):
            shared_firewall_action(live, "verify", previous, desired)
        shared_firewall_action(live, "verify-staged", previous, desired)
        key = "zapret2_voice_telegram_stage"
        self.assertEqual(previous["tables"]["zapret2_voice_telegram"], live.get_table(key))
        live.tables[key] = ["203.0.113.0/24"]
        with self.assertRaisesRegex(AdapterFirewallError, "staging"):
            shared_firewall_action(live, "verify-staged", previous, desired)
        del live.tables[key]
        with self.assertRaisesRegex(AdapterFirewallError, "missing shared IPFW rollback"):
            shared_firewall_action(live, "verify-staged", previous, desired)
        clean = FakeIPFW(previous["rules"], previous["tables"])
        shared_firewall_action(clean, "install", previous, desired)
        shared_firewall_action(clean, "verify-staged", previous, desired)
        shared_firewall_action(clean, "commit", previous, desired)
        shared_firewall_action(clean, "verify", previous, desired)


    def test_precommit_retired_voice_table_must_survive_until_config_save(self):
        previous = fixture(("telegram", "91.108.0.0/16"),
                           ("discord", "203.0.113.0/24"))
        desired = fixture(("telegram", "91.108.13.10"))
        retired = "zapret2_voice_discord"
        live = FakeIPFW(previous["rules"], previous["tables"])
        shared_firewall_action(live, "install", previous, desired)
        shared_firewall_action(live, "verify-staged", previous, desired)
        del live.tables[retired]
        before = (deepcopy(live.rules), deepcopy(live.tables), list(live.ops))
        for action in ("verify-staged", "rollback"):
            with self.assertRaisesRegex(AdapterFirewallError, "missing shared IPFW rollback retired"):
                shared_firewall_action(live, action, previous, desired)
            self.assertEqual((live.rules, live.tables, live.ops), before)
        # Partial cleanup after commit remains retryable; it must NOT be
        # mistaken for a reversible pre-Config image.
        shared_firewall_action(live, "verify-cleanup", previous, desired)
        shared_firewall_action(live, "commit", previous, desired)
        shared_firewall_action(live, "verify", previous, desired)
        clean = FakeIPFW(previous["rules"], previous["tables"])
        shared_firewall_action(clean, "install", previous, desired)
        shared_firewall_action(clean, "rollback", previous, desired)
        self.assertEqual((clean.rules, clean.tables), (previous["rules"], previous["tables"]))

    def test_rejected_native_rule_add_retains_first_typed_cause_after_rollback(self):
        from voice_ipfw_adapter import IPFWRuleAddRejected
        class RejectFirstAdd(FakeIPFW):
            def add_rule(self, number, argv):
                if not self.failed:
                    self.failed = True
                    raise IPFWRuleAddRejected("IPFW rule add command refused")
                return super().add_rule(number, argv)
        previous = fixture()
        desired = fixture(("telegram", "91.108.0.0/16"))
        adapter = RejectFirstAdd(previous["rules"], previous["tables"])
        with self.assertRaisesRegex(transaction.VoiceFirewallError,
                                    "previous owned state restored") as caught:
            transaction.apply_transaction(adapter, previous, desired)
        self.assertIsInstance(caught.exception.__cause__, IPFWRuleAddRejected)
        transaction.verify_prior_state(adapter, previous, previous)

    def test_successful_noop_install_is_detected_and_previous_state_restored(self):
        class NoopFirstAdd(FakeIPFW):
            def add_rule(self, number, argv):
                if not self.failed:
                    self.failed = True
                    return
                super().add_rule(number, argv)
        previous = fixture()
        desired = fixture(("telegram", "91.108.0.0/16"))
        adapter = NoopFirstAdd(previous["rules"], previous["tables"])
        with self.assertRaisesRegex(transaction.VoiceFirewallError,
                                    "previous owned state restored"):
            transaction.apply_transaction(adapter, previous, desired)
        transaction.verify_prior_state(adapter, previous, previous)

    def test_successful_noop_restore_is_reported_as_incomplete(self):
        class NoopRestore(FakeIPFW):
            def add_rule(self, number, argv):
                if self.failed:
                    return
                super().add_rule(number, argv)
        previous = fixture()
        desired = fixture(("telegram", "91.108.0.0/16"))
        adapter = NoopRestore(previous["rules"], previous["tables"], failure="add_rule")
        with self.assertRaisesRegex(transaction.VoiceFirewallError, "rollback incomplete"):
            transaction.apply_transaction(adapter, previous, desired)

    def test_successful_noop_cleanup_cannot_report_completion(self):
        class NoopDestroy(FakeIPFW):
            def destroy_table(self, name):
                return
        previous = fixture()
        desired = fixture(("telegram", "91.108.0.0/16"))
        adapter = NoopDestroy(previous["rules"], previous["tables"])
        transaction.apply_transaction(adapter, previous, desired)
        with self.assertRaisesRegex(transaction.VoiceFirewallError, "stage table"):
            transaction.cleanup_committed(adapter, previous, desired)

    def test_first_activation_produces_scoped_ipfw_and_keeps_old_ordinary(self):
        previous = fixture()
        desired = fixture(("telegram","91.108.0.0/16"))
        adapter = FakeIPFW(rules=previous["rules"],tables=previous["tables"])
        transaction.apply_transaction(adapter, previous, desired)
        self.assertEqual(desired["rules"], adapter.list_rules(19000,19010))
        self.assertEqual(["91.108.0.0/16"],adapter.get_table("zapret2_voice_telegram"))
        self.assertEqual([], adapter.get_table("zapret2_voice_telegram_stage"))
        self.assertNotIn("to", [])
        self.assertIn("table(zapret2_voice_telegram)", adapter.rules[19000])
        self.assertEqual("tcp", adapter.rules[19001][2])
        self.assertEqual("udp", adapter.rules[19002][2])

    def test_native_ipfw_address_tables_are_sets_not_ordered_lists(self):
        original = fixture(("telegram", "91.108.0.0/16\n91.108.13.10"))
        wanted = fixture(("telegram", "91.108.0.0/16\n91.108.13.10"))
        live = FakeIPFW(original["rules"], original["tables"])
        live.tables["zapret2_voice_telegram"] = list(
            reversed(live.tables["zapret2_voice_telegram"])
        )
        transaction.verify_prior_state(live, original, wanted)
        self.assertTrue(transaction.table_contents_equal(
            ["91.108.13.10", "91.108.0.0/16"],
            ["91.108.0.0/16", "91.108.13.10"],
        ))
        self.assertFalse(transaction.table_contents_equal(
            ["91.108.13.10", "91.108.13.10"],
            ["91.108.0.0/16", "91.108.13.10"],
        ))

    def test_failed_ipfw_operations_restore_rules_and_all_new_tables(self):
        previous = fixture()
        desired = fixture(("telegram","91.108.0.0/16"))
        for step in ("create_table","add_table_entry","swap_tables","delete_rule","add_rule"):
            with self.subTest(step=step):
                adapter = FakeIPFW(previous["rules"],previous["tables"],failure=step)
                with self.assertRaisesRegex(transaction.VoiceFirewallError,"previous owned state restored"):
                    transaction.apply_transaction(adapter,previous,desired)
                self.assertEqual(previous["rules"], adapter.list_rules(19000,19010))
                self.assertIsNone(adapter.get_table("zapret2_voice_telegram"))
                self.assertIsNone(adapter.get_table("zapret2_voice_telegram_stage"))

    def test_existing_active_table_restored_after_failed_replacement(self):
        previous = fixture(("telegram","91.108.0.0/16"))
        desired = fixture(("telegram","91.108.4.0/22"))
        adapter = FakeIPFW(previous["rules"],previous["tables"],failure="add_rule")
        with self.assertRaisesRegex(transaction.VoiceFirewallError,"restored"):
            transaction.apply_transaction(adapter,previous,desired)
        self.assertEqual(previous["rules"], adapter.rules)
        self.assertEqual(["91.108.0.0/16"],adapter.get_table("zapret2_voice_telegram"))
        self.assertIsNone(adapter.get_table("zapret2_voice_telegram_stage"))

    def test_multiple_tables_swapped_and_rolled_back_atomically(self):
        previous=fixture(("telegram","91.108.0.0/16"))
        desired=fixture(("telegram","91.108.4.0/22"),("discord","203.0.113.0/24"))
        adapter=FakeIPFW(previous["rules"],previous["tables"],failure="add_rule")
        with self.assertRaisesRegex(transaction.VoiceFirewallError,"restored"):
            transaction.apply_transaction(adapter,previous,desired)
        self.assertEqual(previous["rules"],adapter.rules)
        self.assertEqual(["91.108.0.0/16"],adapter.get_table("zapret2_voice_telegram"))
        for name in ("zapret2_voice_telegram_stage","zapret2_voice_discord",
                     "zapret2_voice_discord_stage"):
            self.assertIsNone(adapter.get_table(name))

    def test_conflicts_refused_before_destructive_work(self):
        previous=fixture()
        desired=fixture(("telegram","91.108.0.0/16"))
        samples=[
            FakeIPFW({19000:["allow","ip","from","any","to","any"]}),
            FakeIPFW(previous["rules"],{"zapret2_voice_telegram":["1.1.1.1"]}),
            FakeIPFW(previous["rules"],{"zapret2_voice_telegram_stage":[]}),
        ]
        for adapter in samples:
            with self.subTest(state=(adapter.rules,adapter.tables)):
                before=(deepcopy(adapter.rules),deepcopy(adapter.tables))
                with self.assertRaises(transaction.VoiceFirewallError):
                    transaction.apply_transaction(adapter,previous,desired)
                self.assertEqual(before,(adapter.rules,adapter.tables))
                self.assertFalse(adapter.ops)

    def test_foreign_rules_outside_plugin_owned_range_untouched(self):
        previous=fixture()
        desired=fixture(("telegram","91.108.0.0/16"))
        live=dict(previous["rules"])
        live[18500]=["allow","ip","from","any","to","any"]
        adapter=FakeIPFW(live,previous["tables"])
        transaction.apply_transaction(adapter,previous,desired)
        self.assertEqual(["allow","ip","from","any","to","any"],adapter.rules[18500])

    def test_reject_invalid_rule_plan_without_transport_access(self):
        good=fixture(("telegram","91.108.0.0/16"))
        bad=deepcopy(good)
        bad["rules"][19000][6] = "any"
        # The underlying capture argv is checked when preparing desired.
        profile = {
            "schema":1,"wan":"vtnet1","divert_port":989,
            "rule_base":19000,"rule_max":19010,"ordinary_rule_base":19001,
            "voice":[{
                "service":"telegram","rule":19000,"table":"zapret2_voice_telegram",
                "argv":bad["rules"][19000],"destinations":["91.108.0.0/16"],
                "destination_count":1
            }]
        }
        with self.assertRaisesRegex(transaction.VoiceFirewallError,"outside destination-scoped"):
            transaction.prepare_desired(profile,"443","596-599")
        profile["voice"][0]["argv"]=good["rules"][19000]
        profile["voice"][0]["destinations"]=["1.1.1.1;rm"]
        with self.assertRaisesRegex(transaction.VoiceFirewallError,"IPv4"):
            transaction.prepare_desired(profile,"443","596-599")
        # A valid empty ordinary/no-Voice candidate now owns no IPFW rules.
        zero = transaction.prepare_desired(
            {**profile, "voice": [], "ordinary_rule_base": 19000}, "", "")
        self.assertEqual({}, zero["rules"])
        self.assertEqual({}, zero["tables"])

    def test_mixed_family_voice_tables_use_original_transaction_and_rollback(self):
        old = fixture(("telegram", "91.108.0.0/16"))
        new = fixture(("telegram", "91.108.0.0/16\n2001:db8:1::/48"))
        self.assertEqual(["91.108.0.0/16", "2001:db8:1::/48"],
                         new["tables"]["zapret2_voice_telegram"])
        adapter = FakeIPFW(old["rules"], old["tables"], failure="add_table_entry")
        with self.assertRaises((OSError, transaction.VoiceFirewallError)):
            transaction.apply_transaction(adapter, old, new)
        self.assertEqual(old["tables"], adapter.tables)
        self.assertEqual(old["rules"], adapter.rules)

    def test_postcommit_cleanup_enables_repeat_reconfigure_and_disable(self):
        initial = fixture()
        first = fixture(("telegram", "91.108.0.0/16"))
        second = fixture(("telegram", "91.108.4.0/22"),
                         ("discord", "203.0.113.0/24"))
        adapter = FakeIPFW(initial["rules"], initial["tables"])
        transaction.apply_transaction(adapter, initial, first)
        self.assertIsNotNone(adapter.get_table("zapret2_voice_telegram_stage"))
        transaction.cleanup_committed(adapter, initial, first)
        self.assertIsNone(adapter.get_table("zapret2_voice_telegram_stage"))
        transaction.apply_transaction(adapter, first, second)
        transaction.cleanup_committed(adapter, first, second)
        self.assertEqual(second["rules"], adapter.list_rules(19000, 19010))
        self.assertEqual(second["tables"], {
            n: adapter.get_table(n) for n in second["tables"]
        })
        self.assertFalse(any(name.endswith("_stage") for name in adapter.tables))
        transaction.apply_transaction(adapter, second, initial)
        transaction.cleanup_committed(adapter, second, initial)
        self.assertEqual(initial["rules"], adapter.list_rules(19000, 19010))
        self.assertEqual(initial["tables"], adapter.tables)


    def test_readonly_partial_cleanup_accepts_only_exact_owned_stage_subset(self):
        desired = fixture(("telegram", "91.108.0.0/16"),
                          ("discord", "203.0.113.0/24"))
        empty = {"rule_base": desired["rule_base"], "rule_max": desired["rule_max"],
                 "rules": {}, "tables": {}}
        live = FakeIPFW()
        shared_firewall_action(live, "install", empty, desired)
        mutation_count = len(live.ops)
        shared_firewall_action(live, "verify-cleanup", empty, desired)
        self.assertEqual(mutation_count, len(live.ops))
        # One stage was already destroyed before a simulated power cut.
        live.destroy_table("zapret2_voice_telegram_stage")
        mutation_count = len(live.ops)
        shared_firewall_action(live, "verify-cleanup", empty, desired)
        self.assertEqual(mutation_count, len(live.ops))
        # Unknown stages and modified rules are never treated as ours.
        live.tables["zapret2_voice_discord_stage"] = ["198.51.100.0/24"]
        with self.assertRaisesRegex(AdapterFirewallError, "staging"):
            shared_firewall_action(live, "verify-cleanup", empty, desired)
        live.tables["zapret2_voice_discord_stage"] = []
        live.rules[19009] = ["allow", "ip", "from", "any", "to", "any"]
        with self.assertRaisesRegex(AdapterFirewallError, "rules"):
            shared_firewall_action(live, "verify-cleanup", empty, desired)
        del live.rules[19009]
        shared_firewall_action(live, "commit", empty, desired)
        shared_firewall_action(live, "verify", empty, desired)
        shared_firewall_action(live, "verify-cleanup", empty, desired)
        self.assertFalse(any(name.endswith("_stage") for name in live.tables))

    def test_postcommit_cleanup_rejects_foreign_and_is_retryable(self):
        initial = fixture()
        first = fixture(("telegram", "91.108.0.0/16"))
        adapter = FakeIPFW(initial["rules"], initial["tables"])
        transaction.apply_transaction(adapter, initial, first)
        adapter.tables["zapret2_voice_telegram_stage"] = ["8.8.8.8"]
        before = deepcopy(adapter.tables)
        with self.assertRaisesRegex(transaction.VoiceFirewallError, "staging table changed"):
            transaction.cleanup_committed(adapter, initial, first)
        self.assertEqual(before, adapter.tables)
        adapter.tables["zapret2_voice_telegram_stage"] = []
        adapter.failure = "destroy_table"
        with self.assertRaises(OSError):
            transaction.cleanup_committed(adapter, initial, first)
        self.assertIsNotNone(adapter.get_table("zapret2_voice_telegram_stage"))
        adapter.failure = None
        transaction.cleanup_committed(adapter, initial, first)
        transaction.cleanup_committed(adapter, initial, first)
        self.assertIsNone(adapter.get_table("zapret2_voice_telegram_stage"))

    def test_failed_add_collision_does_not_delete_racing_foreign_rule(self):
        class InjectForeignDuringAdd(FakeIPFW):
            def add_rule(self, number, argv):
                if number == 19000 and not self.failed:
                    self.failed = True
                    self.rules[number] = ["allow","ip","from","any","to","any"]
                    raise OSError("foreign concurrently inserted")
                return super().add_rule(number, argv)
        initial = fixture()
        desired = fixture(("telegram", "91.108.0.0/16"))
        adapter = InjectForeignDuringAdd(initial["rules"], initial["tables"])
        with self.assertRaisesRegex(transaction.VoiceFirewallError, "rollback incomplete"):
            transaction.apply_transaction(adapter, initial, desired)
        self.assertEqual(["allow","ip","from","any","to","any"], adapter.rules[19000])

if __name__ == "__main__":
    unittest.main(verbosity=2)
