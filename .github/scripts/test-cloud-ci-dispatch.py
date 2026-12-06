import copy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock

spec = importlib.util.spec_from_file_location("broker", Path(__file__).with_name("cloud-ci-dispatch.py"))
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
SHA = "a" * 40
REF = "ci/cloud/" + SHA
NAME = b.ROUTES["pkg-reboot"][0]


class TestDispatch(unittest.TestCase):
    def setUp(self):
        self.job = {"schema": 1, "source": SHA, "route": "pkg-reboot", "reason": "reboot-disposable", "request_id": "c" * 32}
        self.body = json.dumps(self.job, sort_keys=True, separators=(",", ":")) + "\n"
        self.head, self.parent = "d" * 40, "e" * 40
        self.changed = [b.REQUEST]
        self.event = {"ref": b.CONTROL, "sender": {"id": b.OWNER}, "repository": {"full_name": b.REPO}, "after": self.head, "before": self.parent, "created": False, "deleted": False, "forced": False}
        self.responses = {
            "/git/ref/heads/" + REF: {"ref": "refs/heads/" + REF, "object": {"type": "commit", "sha": SHA}},
            "/actions/workflows/" + NAME: {"id": 21, "state": "active", "path": ".github/workflows/" + NAME},
            "/contents/.github/workflows/" + NAME + "?ref=" + SHA: {"type": "file", "path": ".github/workflows/" + NAME},
            "/actions/workflows/21/dispatches": {"workflow_run_id": 55},
            "/actions/runs/55": {"id": 55, "workflow_id": 21, "head_sha": SHA, "event": "workflow_dispatch", "head_branch": REF}}
        self.api = Mock(side_effect=lambda path, data=None: copy.deepcopy(self.responses[path]))

    def run_job(self, attempt="1"):
        return b.dispatch(self.event, self.body, self.head, self.parent, self.changed, self.api, attempt)

    def posts(self):
        return [c for c in self.api.call_args_list if len(c.args) == 2]

    def test_exact_dispatch(self):
        self.assertEqual(self.run_job(), {"state": "DISPATCHED", "source": SHA, "route": "pkg-reboot", "run_id": 55, "request_id": "c" * 32, "control_sha": self.head})
        self.assertEqual(len(self.posts()), 1)
        self.assertEqual(self.posts()[0].args, ("/actions/workflows/21/dispatches", {"ref": REF}))

    def test_replay(self):
        with self.assertRaises(ValueError): self.run_job("2")
        self.api.assert_not_called()

    def test_unauthorized_sender(self):
        self.event["sender"]["id"] = 1
        with self.assertRaises(ValueError): self.run_job()
        self.api.assert_not_called()

    def test_wrong_ref(self):
        self.responses["/git/ref/heads/" + REF]["object"]["sha"] = "b" * 40
        with self.assertRaises(ValueError): self.run_job()
        self.assertEqual(self.posts(), [])

    def test_changed_control_code(self):
        self.changed.append(".github/workflows/cloud-ci-dispatch.yml")
        with self.assertRaises(ValueError): self.run_job()
        self.assertEqual(self.posts(), [])

    def test_invalid_requests(self):
        for change in ({"route": "release"}, {"source": "main"}, {"reason": "routine"}, {"schema": True}, {"args": ["--force"]}):
            with self.subTest(change=change):
                self.body = json.dumps(dict(self.job, **change), sort_keys=True, separators=(",", ":")) + "\n"
                with self.assertRaises(ValueError): b.parse(self.body)
        self.api.assert_not_called()

    def test_missing_run_id(self):
        self.responses["/actions/workflows/21/dispatches"] = {}
        with self.assertRaises(ValueError): self.run_job()
        self.assertEqual(len(self.posts()), 1)

    def test_wrong_run_identity(self):
        self.responses["/actions/runs/55"]["head_sha"] = "b" * 40
        with self.assertRaises(ValueError): self.run_job()
        self.assertEqual(len(self.posts()), 1)

    def test_probe_only_reviewed_source_and_fast_only(self):
        probe = dict(self.job, route="dispatch-probe", reason="dispatch-qualification")
        self.body = json.dumps(probe, sort_keys=True, separators=(",", ":")) + "\n"
        with self.assertRaises(ValueError): self.run_job()
        self.api.assert_not_called()
        sha = b.PROBE_SOURCE
        ref = "ci/cloud/" + sha
        name = b.ROUTES["dispatch-probe"][0]
        self.body = json.dumps(dict(probe, source=sha), sort_keys=True, separators=(",", ":")) + "\n"
        self.responses["/git/ref/heads/" + ref] = {"ref": "refs/heads/" + ref, "object": {"type": "commit", "sha": sha}}
        self.responses["/actions/workflows/" + name] = {"id": 21, "state": "active", "path": ".github/workflows/" + name}
        self.responses["/contents/.github/workflows/" + name + "?ref=" + sha] = {"type": "file", "path": ".github/workflows/" + name}
        self.responses["/actions/runs/55"].update(head_sha=sha, head_branch=ref)
        self.assertEqual(self.run_job()["source"], sha)
        self.assertEqual(self.posts()[0].args, ("/actions/workflows/21/dispatches", {"ref": ref, "inputs": {"fast_only": "true"}}))

    def test_reviewed_native_caller_routes(self):
        expected = {
            "g03-setup": "g03-native-disposable-first-install.yml",
            "g04-config": "g04-native-disposable-config-init.yml",
            "g06-voice": "g06-native-shared-voice.yml",
            "g07-lifecycle": "g07-native-lifecycle.yml",
            "protected-pkg": "protected-native-pkg-update.yml",
            "g05-wan-tun": "g05-native-running-wan-apply.yml",
            "g06-voice-rollback": "g06-native-fault-rollback.yml",
        }
        for route, name in expected.items():
            with self.subTest(route=route):
                self.api.reset_mock()
                self.body = json.dumps(dict(self.job, route=route,
                    reason="native-caller-qualification"), sort_keys=True,
                    separators=(",", ":")) + "\n"
                self.responses["/actions/workflows/" + name] = {
                    "id": 21, "state": "active", "path": ".github/workflows/" + name}
                self.responses["/contents/.github/workflows/" + name + "?ref=" + SHA] = {
                    "type": "file", "path": ".github/workflows/" + name}
                self.assertEqual(self.run_job()["route"], route)
                self.assertEqual(len(self.posts()), 1)
                self.assertEqual(self.posts()[0].args,
                                 ("/actions/workflows/21/dispatches", {"ref": REF}))
                self.assertIn("/actions/workflows/" + name,
                              [c.args[0] for c in self.api.call_args_list])

    def test_native_caller_routes_refuse_wrong_reason_and_inputs(self):
        for route in ("g03-setup", "g04-config", "g06-voice", "g07-lifecycle", "protected-pkg",
                      "g05-wan-tun", "g06-voice-rollback"):
            for extra in ({"reason": "routine"}, {"reason": "ufs-specific"},
                          {"inputs": {"fast_only": True}}, {"workflow": "release.yml"}):
                with self.subTest(route=route, extra=extra):
                    self.body = json.dumps(dict(dict(self.job, route=route,
                        reason="native-caller-qualification"), **extra),
                        sort_keys=True, separators=(",", ":")) + "\n"
                    with self.assertRaises(ValueError):
                        self.run_job()
        self.api.assert_not_called()

    def test_ufs_is_not_routine_zfs(self):
        self.body = json.dumps(dict(self.job, route="schema3-ufs", reason="routine"), sort_keys=True, separators=(",", ":")) + "\n"
        with self.assertRaises(ValueError): b.parse(self.body)


if __name__ == "__main__":
    unittest.main()
