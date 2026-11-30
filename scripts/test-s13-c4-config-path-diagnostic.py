#!/usr/bin/env python3
"""Portable bounded non-disclosing C4-B1 XML path diagnostic tests."""
import hashlib
import json
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from s13_c4_config_path_diagnostic import inventory, changes, InventoryRefused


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

    def test_duplicate_and_unknown_positions_are_stable(self):
        a = inventory(config('<general><enabled>1</enabled><enabled>0</enabled></general>'))
        b = inventory(config('<general><enabled>1</enabled><enabled>1</enabled></general>'))
        self.assertEqual(changes(a,b)['changes'], [{
            'path':'Zapret/general[0]/enabled[1]','kind':'value'}])


if __name__ == '__main__':
    unittest.main(verbosity=2)
