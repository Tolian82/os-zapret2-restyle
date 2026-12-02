#!/usr/bin/env python3
"""Source-only checks for the NCE ordinary route. No guest access."""
import ast
from pathlib import Path
import unittest

SOURCE = Path(__file__).with_name("stage2-opnsense-schema3-native-lifecycle.py")
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))
FUNCS = {node.name: node for node in TREE.body if isinstance(node, ast.FunctionDef)}


def calls(node):
    return [n.func.id for n in ast.walk(node)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]


class ReusableAutoSource(unittest.TestCase):
    def test_exact_oracles_shared(self):
        for name, marker in (
            ("verify_auto_no_change", "S13_NATIVE_BOUND_AUTO_NO_CHANGE=PASS"),
            ("verify_stopped_auto_apply", "S13_NATIVE_STOPPED_AUTO_UNCHANGED_APPLY_START=PASS"),
        ):
            self.assertIn(marker, ast.unparse(FUNCS[name]))
            self.assertIn(name, calls(FUNCS["execute"]))
        self.assertIn("verify_stopped_auto_apply", calls(FUNCS["ordinary_auto_lifecycle"]))

    def test_mode_separated_before_setup_and_disposable_sections(self):
        source = ast.unparse(FUNCS["execute"])
        self.assertLess(source.index("NCE_REUSABLE_MODE_CONFLICT"), source.index("reusable_auto_context()"))
        self.assertLess(source.index("reusable_auto_context()"), source.index("verify_native_pkg_and_first_config()"))
        self.assertLess(source.index("return ordinary_auto_lifecycle("), source.index("verify_negative_stopped_lab("))
        self.assertLess(source.index("return ordinary_auto_lifecycle("), source.index("interrupted_original_retirement("))
        self.assertIn("PASS_S12_PUBLIC_BOUND_RESTART_ROLLBACK", source)
        self.assertIn("PASS_S13_C3_REAL_STOPPED_P2C_NATIVE_SOURCE_INJECTION", source)

    def test_guard_binding_is_read_only(self):
        source = ast.unparse(FUNCS["reusable_auto_context"])
        for marker in ("allow-stopped-purge", "request.json", "pending.json",
                       "result.json", "s13-auto-lifecycle", "kern.vm_guest", "zfs",
                       "0o700", "0o600"):
            # ast.unparse normalizes octal literals.
            expected = str(int(marker, 8)) if marker.startswith("0o") else marker
            self.assertIn(expected, source)
        for forbidden in ("write_bytes(", "unlink(", "mkdir(", "chmod(", "flock("):
            self.assertNotIn(forbidden, source)

    def test_ordinary_scope(self):
        node = FUNCS["ordinary_auto_lifecycle"]
        self.assertEqual([n.args[0].value for n in ast.walk(node)
                          if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                          and n.func.id == "service_action"],
                         ["stop", "start", "restart", "stop"])
        source = ast.unparse(node)
        self.assertIn("PASS_NCE_AUTO_ORDINARY_LIFECYCLE", source)
        self.assertIn("NCE_NATIVE_AUTO_FINAL_STOPPED=PASS", source)
        self.assertIn("reusable_config_projection() == foreign_config", source)
        self.assertIn("g04_runtime.foreign_rules() == foreign_rules", source)
        for forbidden in ("overlay", "kill(", "force", "prepare_private_wan_assignment", "reboot("):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
