#!/usr/bin/env python3
"""Only non-disclosing emitted summaries from generated runtime Config."""
import json
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from s13_c4_runtime_config_diagnostic import (
    inventory, changed, RenderedConfigRefused,
    controlled_fixture_predicates,
)

OLD = (b'# Auto-generated, not editable\n'
       b'ZAPRET_ENABLED="1"\n'
       b'WAN_IF="lo0"\n'
       b'DIVERT_PORT="989"\n'
       b'TRAFFIC_ARGS=$(cat <<' + b"'__ZAPRET_TRAFFIC_ARGS__'\n"
       b'--filter-tcp=443\n'
       b'__ZAPRET_TRAFFIC_ARGS__\n'
       b')\n'
       b'HOSTLIST_MODE="auto"\n'
       b'YOUTUBE_DOMAINS=$(cat <<' + b"'__ZAPRET_YOUTUBE_DOMAINS__'\n"
       b'example.com\n'
       b'__ZAPRET_YOUTUBE_DOMAINS__\n'
       b')\n'
       b'VOICE_TELEGRAM_REQUESTED="1"\n')


class RuntimeConfig(unittest.TestCase):
    def test_controlled_disposable_fixture_reports_booleans_only(self):
        found = controlled_fixture_predicates(OLD)
        self.assertEqual(found, {"ZAPRET_ENABLED": True, "WAN_IF": True,
                                 "HOSTLIST_MODE": True})
        mismatch = controlled_fixture_predicates(
            OLD.replace(b'WAN_IF="lo0"', b'WAN_IF="secret"'))
        self.assertEqual(mismatch, {"ZAPRET_ENABLED": True, "WAN_IF": False,
                                    "HOSTLIST_MODE": True})
        self.assertNotIn("secret", json.dumps(mismatch))

    def test_identical_is_nonmutating(self):
        a = inventory(OLD)
        self.assertEqual(changed(a, a), {
            'schema': 1, 'full_equal': True,
            'variable_order_equal': True, 'changed_keys': [],
            'changed_blocks': 0})

    def test_exact_named_config_change_without_value_disclosure(self):
        before = inventory(OLD)
        after = inventory(OLD.replace(b'WAN_IF="lo0"', b'WAN_IF="igc0"'))
        info = changed(before, after)
        self.assertEqual(info['changed_keys'], ['WAN_IF'])
        self.assertFalse(info['full_equal'])
        self.assertNotIn('igc0', json.dumps(info))

    def test_heredoc_body_must_never_fake_assignment_boundary(self):
        attack = OLD.replace(b'example.com\n',
                             b'WAN_IF=INJECTED-PRIVATE\nexample.com\n')
        info = changed(inventory(OLD), inventory(attack))
        self.assertEqual(info['changed_keys'], ['YOUTUBE_DOMAINS'])
        self.assertNotIn('INJECTED', json.dumps(info))
        self.assertNotIn('example.com', json.dumps(info))

    def test_header_and_runtime_user_blocks_independently_hashed(self):
        a = inventory(OLD)
        b = inventory(OLD.replace(b'Auto-generated', b'Auto-regenerated'))
        self.assertEqual(changed(a,b)['changed_keys'], ['header'])
        c = inventory(OLD.replace(b'VOICE_TELEGRAM_REQUESTED="1"',
                                  b'VOICE_TELEGRAM_REQUESTED="0"'))
        self.assertEqual(changed(a,c)['changed_keys'],
                         ['VOICE_TELEGRAM_REQUESTED'])

    def test_unknown_assignment_never_reveals_private_key_name(self):
        a = inventory(OLD)
        b = inventory(OLD + b'PRIVATE_ACCOUNT_NAME=secret\n')
        info = changed(a, b)
        self.assertEqual(info['changed_keys'], ['unknown'])
        self.assertNotIn('PRIVATE', json.dumps(info))

    def test_unterminated_heredoc_refused(self):
        with self.assertRaises(RenderedConfigRefused):
            inventory(OLD.replace(b'__ZAPRET_YOUTUBE_DOMAINS__\n', b''))
        with self.assertRaises(RenderedConfigRefused):
            inventory(OLD.replace(b'__ZAPRET_YOUTUBE_DOMAINS__\n)\n',
                                  b'__ZAPRET_YOUTUBE_DOMAINS__\nmissing\n'))

    def test_duplicate_assignment_refused(self):
        with self.assertRaises(RenderedConfigRefused):
            inventory(OLD+b'WAN_IF="bad"\n')


if __name__ == '__main__':
    unittest.main(verbosity=2)
