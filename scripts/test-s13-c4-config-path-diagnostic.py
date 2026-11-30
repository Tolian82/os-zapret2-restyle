#!/usr/bin/env python3
"""Portable bounded non-disclosing C4-B1 XML path diagnostic tests."""
import hashlib
import json
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from s13_c4_config_path_diagnostic import (inventory, changes, InventoryRefused,
    version_metadata_only_footprint, root_version_matches_declared_schema,
    config_scope_inventory, config_scope_changes, zapret_root_attribute_index,
    root_attribute_changes, sorted_metadata_only_footprint,
    bounded_boot_metadata_digest)


def config(model, revision='<revision><time>100</time></revision>'):
    return ('<opnsense>' + revision + '<OPNsense><Zapret version="2.0.0">'
            + model + '</Zapret></OPNsense></opnsense>').encode()


class Paths(unittest.TestCase):
    def test_private_values_never_appear(self):
        secret = 'PRIVATE-DOMAIN-AND-TOKEN'
        a = inventory(config('<general><enabled>1</enabled><waninterface>'
                             + secret + '</waninterface></general>'))
        serialized = json.dumps(a)
        self.assertNotIn(secret, serialized)
        self.assertNotIn('PRIVATE', serialized)
        self.assertIn('Zapret/general[0]/waninterface[0]', serialized)

    def test_wan_diff_only(self):
        a = inventory(config('<general><waninterface>lo0</waninterface></general>'))
        b = inventory(config('<general><waninterface>igc0</waninterface></general>'))
        result = changes(a, b)
        self.assertEqual(result['changes'], [{
            'path': 'Zapret/general[0]/waninterface[0]', 'kind': 'value'}])
        self.assertNotIn('lo0', json.dumps(result))
        self.assertNotIn('igc0', json.dumps(result))

    def test_only_revision_change_is_ignored(self):
        a = inventory(config('<general><enabled>1</enabled></general>'))
        b = inventory(config('<general><enabled>1</enabled></general>',
                             revision='<revision><time>200</time></revision>'))
        self.assertEqual(changes(a,b)['changed_count'], 0)

    def test_attributes_distinguished(self):
        a = inventory(config('<general><enabled>1</enabled></general>'))
        b = inventory(config('<general><enabled>1</enabled></general>').replace(
            b'version="2.0.0"', b'version="2.0.1"'))
        self.assertEqual(changes(a,b)['changes'], [
            {'path': 'Zapret', 'kind': 'attributes'}])

    def test_child_added_and_parent_list_changed(self):
        a = inventory(config('<general><enabled>1</enabled></general>'))
        b = inventory(config('<general><enabled>1</enabled><ports>80</ports></general>'))
        result = changes(a,b)
        self.assertEqual(result['changed_count'], 2)
        self.assertEqual(result['changes'], [
            {'path': 'Zapret/general[0]', 'kind': 'child_order'},
            {'path': 'Zapret/general[0]/ports[0]', 'kind': 'added'}])

    def test_unknown_tag_value_not_leaked(self):
        a = inventory(config('<SecretTenantName>private1</SecretTenantName>'))
        b = inventory(config('<SecretTenantName>private2</SecretTenantName>'))
        result = changes(a,b)
        self.assertEqual(result['changes'], [{'path':'Zapret/unknown[0]','kind':'value'}])
        self.assertNotIn('SecretTenantName', json.dumps(result))

    def test_cannot_inject_file_or_other_model_scope(self):
        with self.assertRaises(InventoryRefused):
            inventory(b'<opnsense><OPNsense><Zapret/><Zapret/></OPNsense></opnsense>')
        with self.assertRaises(InventoryRefused):
            inventory(b'<foreign/>')

    def test_bounded_nonleaking_diff(self):
        a = inventory(config('<general><enabled>1</enabled></general>'))
        b = inventory(config('<general><enabled>0</enabled><ports>80</ports></general>'))
        result = changes(a,b,limit=1)
        self.assertEqual(result['changed_count'],3)
        self.assertTrue(result['truncated'])
        self.assertEqual(len(result['changes']), 1)

    def test_exact_only_version_and_revision_changes_are_ignored(self):
        old = config('<general><enabled>1</enabled></general>')
        new = old.replace(b'version="2.0.0"', b'version="2.0.1"')
        self.assertNotEqual(inventory(old), inventory(new))
        self.assertEqual(version_metadata_only_footprint(old)["full_digest"],
                         version_metadata_only_footprint(new)["full_digest"])
        self.assertTrue(root_version_matches_declared_schema(
            new, b'<model><version>2.0.1</version></model>'))
        self.assertFalse(root_version_matches_declared_schema(
            old, b'<model><version>2.0.1</version></model>'))

    def test_missing_to_declared_version_allowed_for_diagnostic_only(self):
        old = config('<hostlist><mode>list</mode></hostlist>').replace(
            b' version="2.0.0"', b'')
        new = config('<hostlist><mode>list</mode></hostlist>', revision=
                     '<revision><time>999</time></revision>')
        self.assertEqual(version_metadata_only_footprint(old)["full_digest"],
                         version_metadata_only_footprint(new)["full_digest"])
        self.assertFalse(root_version_matches_declared_schema(
            old, b'<model><version>2.0.0</version></model>'))
        self.assertTrue(root_version_matches_declared_schema(
            new, b'<model><version>2.0.0</version></model>'))

    def test_reject_any_real_foreign_or_model_field_mutation(self):
        a = config('<hostlist><mode>list</mode></hostlist>')
        for b in (
            config('<hostlist><mode>auto</mode></hostlist>'),
            a.replace(b'<opnsense>', b'<opnsense><foreign>changed</foreign>'),
            a.replace(b'<Zapret version=', b'<Zapret unknown="private" version='),
            a.replace(b'<hostlist>', b'<hostlist unexpected="v">'),
        ):
            with self.subTest(b=b[:25]):
                self.assertNotEqual(
                    version_metadata_only_footprint(a)["full_digest"],
                    version_metadata_only_footprint(b)["full_digest"])

    def test_whole_scope_ignores_exact_two_metadata_nodes(self):
        old = config('<general><enabled>1</enabled></general>',
                     revision='<revision><time>1</time></revision>').replace(
                         b' version="2.0.0"', b'')
        after = config('<general><enabled>1</enabled></general>',
                       revision='<revision><time>999</time></revision>')
        self.assertEqual(config_scope_changes(config_scope_inventory(old),
                           config_scope_inventory(after))["paths"], [])

    def test_whole_scope_locates_foreign_implicit_root_delta(self):
        old = config('<general/>')
        after = old.replace(b'</opnsense>', b'<lastchange>other</lastchange></opnsense>')
        result = config_scope_changes(config_scope_inventory(old),
                                      config_scope_inventory(after))
        self.assertEqual(result["paths"], ["config/lastchange[0]"])

    def test_whole_scope_locates_system_nested_value_without_leak(self):
        old = config('<general/>').replace(b'<OPNsense>',
              b'<system><firmware><plugins>alpha</plugins></firmware></system><OPNsense>')
        after = old.replace(b'>alpha<', b'>PRIVATE_BETA<')
        result = config_scope_changes(config_scope_inventory(old),
                                      config_scope_inventory(after))
        self.assertEqual(result["paths"],
                         ["config/system[0]/firmware[0]"])
        self.assertNotIn("PRIVATE_BETA", json.dumps(result))

    def test_whole_scope_locates_unknown_without_leaking_tag(self):
        old = config('<general/>').replace(b'<OPNsense>',
              b'<CustomerPrivateName>secret0</CustomerPrivateName><OPNsense>')
        after = old.replace(b'secret0', b'secret1')
        result = config_scope_changes(config_scope_inventory(old),
                                      config_scope_inventory(after))
        self.assertEqual(result["paths"], ["config/unknown[0]"])
        self.assertNotIn("CustomerPrivateName", json.dumps(result))

    def test_whole_scope_rejects_foreign_deep_strategy_change(self):
        old = config('<hostlist><mode>list</mode></hostlist>')
        after = config('<hostlist><mode>auto</mode></hostlist>')
        self.assertEqual(config_scope_changes(
            config_scope_inventory(old),config_scope_inventory(after))["paths"],
            ["config/OPNsense[0]/Zapret[0]"])

    def test_zapret_root_attribute_added_without_revealing_value(self):
        before = config('<general/>').replace(b' version="2.0.0"', b'')
        after = config('<general/>')
        diff = root_attribute_changes(zapret_root_attribute_index(before),
                                      zapret_root_attribute_index(after))
        self.assertEqual(diff["changes"], [{"name": "version", "kind": "added"}])
        self.assertNotIn("2.0.0", json.dumps(diff))

    def test_zapret_root_attribute_unknown_name_never_printed(self):
        before = config('<general/>')
        after = before.replace(b' version="2.0.0"',
                    b' CustomerSecretAttr="private" version="2.0.0"')
        diff = root_attribute_changes(zapret_root_attribute_index(before),
                                      zapret_root_attribute_index(after))
        self.assertEqual(diff["changes"],
                         [{"name": "unknown", "kind": "changed"}])
        self.assertNotIn("CustomerSecretAttr", json.dumps(diff))
        self.assertNotIn("private", json.dumps(diff))

    def test_opnsense_known_root_persistence_attribute_is_classified(self):
        old = config('<general><enabled>1</enabled></general>').replace(
            b' version="2.0.0"', b' version="2.0.0" persisted_at="100.00"')
        new = old.replace(b'persisted_at="100.00"', b'persisted_at="200.00"')
        delta = root_attribute_changes(zapret_root_attribute_index(old),
                                       zapret_root_attribute_index(new))
        self.assertEqual(delta["changes"], [
            {"name": "persisted_at", "kind": "changed"}])
        self.assertNotIn("100.00", json.dumps(delta))
        self.assertNotIn("200.00", json.dumps(delta))

    def test_opnsense_model_description_still_part_of_strict_data(self):
        old = config('<general/>').replace(
            b' version="2.0.0"', b' version="2.0.0" description="fixed-model"')
        new = old.replace(b'description="fixed-model"',
                          b'description="foreign-model"')
        self.assertEqual(root_attribute_changes(
            zapret_root_attribute_index(old),
            zapret_root_attribute_index(new))["changes"], [
                {"name": "description", "kind": "changed"}])
        self.assertNotEqual(sorted_metadata_only_footprint(old),
                            sorted_metadata_only_footprint(new))

    def test_full_canonical_digest_ignores_only_attribute_order_and_metadata(self):
        old = config('<general><enabled>1</enabled></general>').replace(
              b' version="2.0.0"', b' order1="a" order2="b" version="2.0.0"')
        new = config('<general><enabled>1</enabled></general>', revision=
              '<revision><time>9999</time></revision>').replace(
              b' version="2.0.0"', b' version="2.0.0" order2="b" order1="a"')
        self.assertEqual(sorted_metadata_only_footprint(old),
                         sorted_metadata_only_footprint(new))
        self.assertNotEqual(version_metadata_only_footprint(old)["full_digest"],
                            version_metadata_only_footprint(new)["full_digest"])

    def test_full_canonical_digest_does_not_mask_foreign_values(self):
        old = config('<general><enabled>1</enabled></general>')
        for new in (
            config('<general><enabled>0</enabled></general>'),
            old.replace(b'<opnsense>', b'<opnsense><lastchange>private</lastchange>'),
            old.replace(b'version="2.0.0"',
                        b'version="2.0.0" extra="private"'),
        ):
            with self.subTest():
                self.assertNotEqual(sorted_metadata_only_footprint(old),
                                    sorted_metadata_only_footprint(new))

    def test_stable_267_basemodel_metadata_only_roundtrip(self):
        model = (b'<model><description>Zapret2 DPI Bypass Configuration</description>'
                 b'<version>2.0.0</version></model>')
        before = config('<general><enabled>1</enabled><waninterface>lo0</waninterface></general>').replace(
            b' version="2.0.0"', b'')
        after = before.replace(
            b'<Zapret>', b'<Zapret version="2.0.0" persisted_at="1796041101.45" '
                         b'description="Zapret2 DPI Bypass Configuration">')
        self.assertEqual(bounded_boot_metadata_digest(before, model),
                         bounded_boot_metadata_digest(after, model))
        self.assertNotEqual(hashlib.sha256(before).hexdigest(),
                            hashlib.sha256(after).hexdigest())

    def test_bounded_boot_metadata_preserves_all_foreign_and_user_fields(self):
        model = b'<model><description>Plugin name</description><version>2.0.0</version></model>'
        old = config('<general><enabled>1</enabled></general>')
        base_digest = bounded_boot_metadata_digest(old, model)
        for modified in (
            old.replace(b'<enabled>1</enabled>', b'<enabled>0</enabled>'),
            old.replace(b'</opnsense>', b'<foreign>secret</foreign></opnsense>'),
            old.replace(b'version="2.0.0"', b'version="2.0.0" unknown="secret"'),
            old.replace(b'version="2.0.0"', b'version="2.0.0" description="altered"'),
            old.replace(b'version="2.0.0"', b'version="2.0.0" persisted_at="bad"'),
            old.replace(b'version="2.0.0"', b'version="99.0.0"'),
        ):
            with self.subTest(changed=modified[:25]):
                try:
                    digest = bounded_boot_metadata_digest(modified, model)
                except InventoryRefused:
                    pass
                else:
                    self.assertNotEqual(digest, base_digest)

    def test_bounded_boot_metadata_ignores_only_root_revision_and_serialization(self):
        model = b'<model><description>Plugin name</description><version>2.0.0</version></model>'
        before = config('<general><enabled>1</enabled></general>')
        after = before.replace(
            b' version="2.0.0"',
            b' persisted_at="1796041101.45" version="2.0.0" description="Plugin name"'
        ).replace(b'<revision><time>100</time></revision>',
                  b'<revision><time>200</time></revision>')
        self.assertEqual(bounded_boot_metadata_digest(before, model),
                         bounded_boot_metadata_digest(after, model))

    def test_bounded_boot_metadata_rejects_model_migration_version_downgrade(self):
        old = config('<general/>').replace(b'version="2.0.0"', b'version="3.0.0"')
        model = b'<model><description>Plugin name</description><version>2.0.0</version></model>'
        with self.assertRaises(InventoryRefused):
            bounded_boot_metadata_digest(old, model)

    def test_duplicate_and_unknown_positions_are_stable(self):
        a = inventory(config('<general><enabled>1</enabled><enabled>0</enabled></general>'))
        b = inventory(config('<general><enabled>1</enabled><enabled>1</enabled></general>'))
        self.assertEqual(changes(a,b)['changes'], [{
            'path':'Zapret/general[0]/enabled[1]','kind':'value'}])


if __name__ == '__main__':
    unittest.main(verbosity=2)
