#!/usr/bin/env python3
"""Portable full Config identity tests; no cold-recovery authorization."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'src/opnsense/scripts/OPNsense/Zapret/backend'
sys.path.insert(0, str(BACKEND))
from config_projection_opnsense import cold_saved_config_identity, NativeProjectionError

SCHEMA = (b'<model><mount>//OPNsense/Zapret</mount>'
          b'<description>Zapret2 DPI Bypass Configuration</description>'
          b'<version>2.0.0</version><items/></model>')


def xml(modelattrs='', *, wan='wan', extra='',
        rev='<revision><time>1</time></revision>',
        external='<system><hostname>router</hostname></system>'):
    return (f'<opnsense>{rev}{external}<OPNsense><Zapret{modelattrs}>'
            f'<general><enabled>0</enabled><waninterface>{wan}</waninterface></general>'
            f'{extra}</Zapret></OPNsense></opnsense>').encode()


class IdentityTests(unittest.TestCase):
    def digest(self, raw, schema=SCHEMA):
        return cold_saved_config_identity(raw, schema)

    def test_native_metadata_only(self):
        current = xml(' version="2.0.0" description="Zapret2 DPI Bypass Configuration"'
                      ' persisted_at="1796040000.00"',
                      rev='<revision><time>2</time><username>root</username></revision>')
        self.assertEqual(self.digest(xml()), self.digest(current))

    def test_attribute_order_and_indentation(self):
        a = xml(extra='<future z="a" a="b"><leaf/></future>')
        b = xml(extra='<future a="b" z="a">\n<leaf />\n</future>')
        self.assertEqual(self.digest(a), self.digest(b))

    def test_config_semantic_changes(self):
        a = xml()
        for b in (xml(wan='opt1'), xml(external='<system><hostname>other</hostname></system>'),
                  xml(extra='<unknown/>'), xml(extra='<!-- retained -->'),
                  xml(extra='<?probe retained?>'), a.replace(b'<enabled>0', b'<enabled>1')):
            with self.subTest(case=b):
                self.assertNotEqual(self.digest(a), self.digest(b))

    def test_whitespace_leaf_and_mixed_text_preserved(self):
        for a, b in (('<unknown/>', '<unknown> </unknown>'),
                     ('<unknown>a<child/>b</unknown>', '<unknown>a<child/>c</unknown>'),
                     ('<unknown><a/><b/></unknown>', '<unknown><b/><a/></unknown>'),
                     ('<unknown>a<child/> </unknown>', '<unknown>a<child/></unknown>'),
                     ('<unknown>\u00a0<child/></unknown>', '<unknown><child/></unknown>'),
                     ('<unknown xml:space="preserve"><nested> <child/></nested></unknown>',
                      '<unknown xml:space="preserve"><nested><child/></nested></unknown>')):
            with self.subTest(case=a):
                self.assertNotEqual(self.digest(xml(extra=a)), self.digest(xml(extra=b)))

    def test_schema_pinned(self):
        self.assertNotEqual(self.digest(xml()), self.digest(xml(), SCHEMA.replace(
            b'<items/>', b'<items><extra/></items>')))

    def test_foreign_metadata_refused(self):
        for attr in (' version="1.0.0"', ' version="3.0.0"', ' description="foreign"',
                     ' persisted_at="invalid"', ' persisted_at="0000000000.00"'):
            with self.subTest(attr=attr), self.assertRaises(NativeProjectionError):
                self.digest(xml(attr))
        self.assertNotEqual(self.digest(xml()), self.digest(xml(' foreign="x"')))

    def test_ambiguous_xml_refused(self):
        for raw in (b'', b'<wrong/>', b'<!DOCTYPE opnsense>' + xml(),
                    xml().decode().encode('utf-16'), b'\xff' + xml(),
                    b'<?xml version="1.0" encoding="ISO-8859-1"?>' + xml(),
                    xml(rev='<revision/><revision/>'), xml(rev='<revision/>foreign'),
                    xml().replace(b'</OPNsense>', b'<Zapret/></OPNsense>'),
                    xml().replace(b'</opnsense>', b'<OPNsense/></opnsense>'),
                    xml(extra='<unknown xml:space="bad"/>')):
            with self.subTest(raw=raw[:80]), self.assertRaises(NativeProjectionError):
                self.digest(raw)

    def test_initial_zero_version_requires_explicit_pristine_scope(self):
        initial = xml(' version="0.0.0"')
        with self.assertRaises(NativeProjectionError):
            self.digest(initial)
        current = xml(' version="2.0.0"')
        self.assertEqual(cold_saved_config_identity(initial, SCHEMA, pristine_zero_version=True),
                         cold_saved_config_identity(current, SCHEMA, pristine_zero_version=True))
        self.assertNotEqual(cold_saved_config_identity(initial, SCHEMA, pristine_zero_version=True),
                            cold_saved_config_identity(xml(' version="2.0.0"', wan='opt1'), SCHEMA,
                                                       pristine_zero_version=True))
        for value in ('0.0.1', '1.0.0', '3.0.0'):
            with self.subTest(value=value), self.assertRaises(NativeProjectionError):
                cold_saved_config_identity(xml(f' version="{value}"'), SCHEMA,
                                           pristine_zero_version=True)
        with self.assertRaises(NativeProjectionError):
            cold_saved_config_identity(initial, SCHEMA.replace(b'2.0.0', b'3.0.0'),
                                       pristine_zero_version=True)

    def test_namespace_declarations_refused_not_erased(self):
        for extra in ('<unknown xmlns:x="urn:first">x:value</unknown>',
                      '<unknown xmlns:x="urn:second">x:value</unknown>',
                      '<unknown xmlns="urn:other"/>'):
            with self.subTest(extra=extra), self.assertRaisesRegex(
                    NativeProjectionError, 'COLD_CONFIG_NAMESPACE_UNQUALIFIED'):
                self.digest(xml(extra=extra))

    def test_bad_schema_refused(self):
        for schema in (b'', SCHEMA.replace(b'//OPNsense/Zapret', b'//other'),
                       SCHEMA.replace(b'2.0.0', b'x'),
                       SCHEMA.replace(b'</model>', b'<version>2.0.0</version></model>')):
            with self.subTest(schema=schema), self.assertRaises(NativeProjectionError):
                self.digest(xml(), schema)

    def test_pure_identity_never_opens_files_or_starts_processes(self):
        with patch('builtins.open', side_effect=AssertionError('open')), \
             patch('os.open', side_effect=AssertionError('os.open')), \
             patch('subprocess.Popen', side_effect=AssertionError('spawn')):
            self.assertRegex(self.digest(xml()), r'^[0-9a-f]{64}$')


if __name__ == '__main__':
    unittest.main(verbosity=2)
