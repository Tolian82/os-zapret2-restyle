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
        self.job = {"schema": 1, "source": SHA, "route": "pkg-reboot", "reason": "reboot-disposable"}
        self.issue = {"number": 17, "title": b.TITLE, "user": {"id": b.OWNER}, "state": "open"}
        self.issue["body"] = json.dumps(self.job, sort_keys=True, separators=(",", ":"))
        self.event = {"action": "opened", "sender": {"id": b.OWNER}, "repository": {"full_name": b.REPO}, "issue": self.issue}
        self.responses = {"/issues/17": self.issue,
            "/git/ref/heads/" + REF: {"ref": "refs/heads/" + REF, "object": {"type": "commit", "sha": SHA}},
            "/actions/workflows/" + NAME: {"id": 21, "state": "active", "path": ".github/workflows/" + NAME},
            "/contents/.github/workflows/" + NAME + "?ref=" + SHA: {"type": "file", "path": ".github/workflows/" + NAME},
            "/actions/workflows/21/dispatches": {"workflow_run_id": 55},
            "/actions/runs/55": {"id": 55, "workflow_id": 21, "head_sha": SHA, "event": "workflow_dispatch", "head_branch": REF}}
        self.api = Mock(side_effect=lambda path, data=None: copy.deepcopy(self.responses[path]))

    def run_job(self, attempt="1"):
        return b.dispatch(self.event, self.api, attempt)

    def posts(self):
        return [c for c in self.api.call_args_list if len(c.args) == 2]

    def test_exact_dispatch(self):
        self.assertEqual(self.run_job(), {"state": "DISPATCHED", "source": SHA, "route": "pkg-reboot", "run_id": 55, "issue": 17})
        self.assertEqual(len(self.posts()), 1)
        self.assertEqual(self.posts()[0].args, ("/actions/workflows/21/dispatches", {"ref": REF, "return_run_details": True}))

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

    def test_mutated_issue(self):
        self.responses["/issues/17"] = dict(self.issue, state="closed")
        with self.assertRaises(ValueError): self.run_job()
        self.assertEqual(self.posts(), [])

    def test_invalid_requests(self):
        for change in ({"route": "release"}, {"source": "main"}, {"reason": "routine"}, {"schema": True}, {"args": ["--force"]}):
            with self.subTest(change=change):
                self.issue["body"] = json.dumps(dict(self.job, **change), sort_keys=True, separators=(",", ":"))
                with self.assertRaises(ValueError): b.parse(self.issue)
        self.api.assert_not_called()

    def test_missing_run_id(self):
        self.responses["/actions/workflows/21/dispatches"] = {}
        with self.assertRaises(ValueError): self.run_job()
        self.assertEqual(len(self.posts()), 1)

    def test_wrong_run_identity(self):
        self.responses["/actions/runs/55"]["head_sha"] = "b" * 40
        with self.assertRaises(ValueError): self.run_job()
        self.assertEqual(len(self.posts()), 1)

    def test_ufs_is_not_routine_zfs(self):
        self.issue["body"] = json.dumps(dict(self.job, route="schema3-ufs", reason="routine"), sort_keys=True, separators=(",", ":"))
        with self.assertRaises(ValueError): b.parse(self.issue)


if __name__ == "__main__":
    unittest.main()
