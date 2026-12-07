#!/usr/bin/env python3
"""Owner-only cloud dispatch; no candidate checkout, commands, secrets or retry."""
import json
import os
import re
import sys
import subprocess
from pathlib import Path
import time
import urllib.error
import urllib.request

REPO = "Tolian82/os-zapret2-restyle"
OWNER = 309637356
CONTROL = "refs/heads/ci/cloud-dispatch-bridge"
REQUEST = ".github/cloud-ci-request.json"
PROBE_SOURCE = "f4d059292b0729b9fed9563401476a87e60aad5e"
# One exact recovery of the missing G07 push admission, not a generic ref
# override or a new caller-selectable workflow. Keep the existing token.
ACK_RECOVERY_ROUTE = "g07-ack-reload-recovery"
ACK_RECOVERY_SOURCE = "cce81a06f69a6789f0773f2bb68ef02ea1ebf414"
ACK_RECOVERY_WORKFLOW = 412447308
ACK_RECOVERY_WORKFLOW_BLOB = "43b3e5663a273655933bf1d1a5cdfd3d0bd15ed0"
# Reviewed, existing test-only workflows on the default branch. The first
# route is an intentional UFS regression, never an equivalent ZFS result.
ROUTES = {
    "schema3-ufs": ("tz6v4-schema3-native-lifecycle.yml", "ufs-specific"),
    "pkg-reboot": ("stage0-opnsense-real-boot-pkg-recovery.yml", "reboot-disposable"),
    "voice-reboot": ("stage5-native-real-shared-voice-reboot.yml", "reboot-disposable"),
    "dispatch-probe": ("stage5-native-real-shared-voice-reboot.yml", "dispatch-qualification"),
    # Owner decision 2026-12-04: no routine human dispatch for these
    # existing disposable native acceptance routes. Fixed default inputs;
    # no generic workflow name or permission change.
    "g03-setup": ("g03-native-disposable-first-install.yml", "native-caller-qualification"),
    "g04-config": ("g04-native-disposable-config-init.yml", "native-caller-qualification"),
    "g06-voice": ("g06-native-shared-voice.yml", "native-caller-qualification"),
    "g07-lifecycle": ("g07-native-lifecycle.yml", "native-caller-qualification"),
    ACK_RECOVERY_ROUTE: ("g07-native-lifecycle.yml", "native-caller-qualification"),
    "protected-pkg": ("protected-native-pkg-update.yml", "native-caller-qualification"),
    "g05-wan-tun": ("g05-native-running-wan-apply.yml", "native-caller-qualification"),
    "g06-voice-rollback": ("g06-native-fault-rollback.yml", "native-caller-qualification"),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parse(body):
    require(isinstance(body, str) and len(body) <= 512, "Request size")
    obj = json.loads(body)
    require(type(obj) is dict and set(obj) == {"schema", "source", "route", "reason", "request_id"}
            and type(obj["schema"]) is int and obj["schema"] == 1, "Request schema")
    require(type(obj["source"]) is str and re.fullmatch(r"[0-9a-f]{40}", obj["source"]),
            "Exact source SHA required")
    require(type(obj["request_id"]) is str and re.fullmatch(r"[0-9a-f]{32}", obj["request_id"]),
            "Request identity required")
    require(type(obj["route"]) is str and obj["route"] in ROUTES, "Unknown cloud route")
    require(obj["reason"] == ROUTES[obj["route"]][1], "Route reason mismatch")
    require(obj["route"] != "dispatch-probe" or obj["source"] == PROBE_SOURCE, "Probe source not reviewed")
    require(obj["route"] != ACK_RECOVERY_ROUTE or obj["source"] == ACK_RECOVERY_SOURCE,
            "ACK recovery source not reviewed")
    require(body == json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n", "Noncanonical request")
    return obj


def dispatch(event, body, head, parent, changed, api, attempt, sleep=time.sleep):
    require(attempt == "1", "Replay refused; inspect the original run")
    require(event.get("ref") == CONTROL and event.get("sender", {}).get("id") == OWNER
            and event.get("repository", {}).get("full_name") == REPO
            and all(event.get(k) is False for k in ("created", "deleted", "forced")), "Unauthorized event")
    require(event.get("after") == head and event.get("before") == parent
            and changed == [REQUEST], "Only one direct request-only commit is permitted")
    job = parse(body)
    sha = job["source"]
    ack_recovery = job["route"] == ACK_RECOVERY_ROUTE
    ref = ("ci/native/s14-ack-reload/" if ack_recovery else "ci/cloud/") + sha
    ref_path = "/git/ref/heads/" + ref
    def check_ref():
        found = api(ref_path)
        require(found.get("ref") == "refs/heads/" + ref
                and found.get("object", {}).get("type") == "commit"
                and found["object"].get("sha") == sha, "Exact cloud ref mismatch")
    check_ref()
    name = ROUTES[job["route"]][0]
    wf = api("/actions/workflows/" + name)
    wid = wf.get("id")
    require(type(wid) is int and wid > 0 and wf.get("state") == "active"
            and wf.get("path") == ".github/workflows/" + name, "Workflow unavailable")
    target = api("/contents/.github/workflows/" + name + "?ref=" + sha)
    require(target.get("type") == "file" and target.get("path") == wf["path"], "Workflow missing at source")
    check_ref()
    if ack_recovery:
        require(wid == ACK_RECOVERY_WORKFLOW and target.get("sha") == ACK_RECOVERY_WORKFLOW_BLOB,
                "ACK recovery workflow not reviewed")
        # Do not rely on a push-only list or dispatch on an ambiguous result.
        # Any existing run (including terminal) fences this one-time recovery.
        observed = api("/actions/workflows/" + str(wid) + "/runs?head_sha=" + sha + "&per_page=1")
        require(type(observed) is dict and type(observed.get("total_count")) is int
                and observed["total_count"] == 0 and observed.get("workflow_runs") == [],
                "ACK recovery prior admission not excluded")
        check_ref()
    # Exactly one POST. A timeout or ambiguous result is never retried.
    payload = {"ref": ref}
    if job["route"] == "dispatch-probe":
        payload["inputs"] = {"fast_only": "true"}
    result = api("/actions/workflows/" + str(wid) + "/dispatches", payload)
    run_id = result.get("workflow_run_id")
    require(type(run_id) is int and run_id > 0, "Dispatch unconfirmed; inspect Actions, do not retry")
    print("CLOUD_DISPATCH_RUN_ID=" + str(run_id), flush=True)
    # GitHub may expose the returned run after a short propagation delay.
    for i in range(5):
        try:
            run = api("/actions/runs/" + str(run_id))
            break
        except urllib.error.HTTPError as error:
            if error.code != 404 or i == 4:
                raise
            sleep(2)
    require(run.get("id") == run_id and run.get("workflow_id") == wid
            and run.get("head_sha") == sha and run.get("event") == "workflow_dispatch"
            and run.get("head_branch") == ref, "Dispatched run identity mismatch")
    check_ref()
    return {"state": "DISPATCHED", "source": sha, "route": job["route"],
            "run_id": run_id, "request_id": job["request_id"], "control_sha": head}


def main():
    require(os.environ.get("GITHUB_REPOSITORY") == REPO, "Repository mismatch")
    require(os.environ.get("GITHUB_EVENT_NAME") == "push", "Event mismatch")
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        event = json.load(f)
    token = os.environ["GH_TOKEN"]
    def api(path, data=None):
        request = urllib.request.Request("https://api.github.com/repos/" + REPO + path,
            data=None if data is None else json.dumps(data).encode(), headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "X-GitHub-Api-Version": "2026-03-10",
            })
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()
    lineage = git("rev-list", "--parents", "-n1", "HEAD").split()
    require(len(lineage) == 2, "Direct single-parent commit required")
    head, parent = lineage
    require(head == os.environ.get("GITHUB_SHA"), "Checkout mismatch")
    changed = git("diff", "--name-only", parent, head).splitlines()
    body = Path(REQUEST).read_text(encoding="utf-8")
    report = dispatch(event, body, head, parent, changed, api, os.environ.get("GITHUB_RUN_ATTEMPT"))
    print(json.dumps(report, sort_keys=True))
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
        f.write("## Cloud dispatch accepted (not test PASS)\n\n")
        f.write("[Native workflow run](https://github.com/" + REPO + "/actions/runs/" + str(report["run_id"]) + ")\n\n")
        f.write("Exact source: `" + report["source"] + "`\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as exc:
        # Do not log request/response data or authorization headers.
        print("CLOUD_DISPATCH_REFUSED_OR_UNCONFIRMED: " + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
