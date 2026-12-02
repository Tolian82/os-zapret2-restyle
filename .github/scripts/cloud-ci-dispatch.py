#!/usr/bin/env python3
"""Owner-only cloud dispatch; no candidate checkout, commands, secrets or retry."""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

REPO = "Tolian82/os-zapret2-restyle"
OWNER = 309637356
TITLE = "CI-CLOUD-v1"
# Reviewed, existing test-only workflows on the default branch. The first
# route is an intentional UFS regression, never an equivalent ZFS result.
ROUTES = {
    "schema3-ufs": ("tz6v4-schema3-native-lifecycle.yml", "ufs-specific"),
    "pkg-reboot": ("stage0-opnsense-real-boot-pkg-recovery.yml", "reboot-disposable"),
    "voice-reboot": ("stage5-native-real-shared-voice-reboot.yml", "reboot-disposable"),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parse(issue):
    require(issue.get("title") == TITLE and issue.get("user", {}).get("id") == OWNER
            and issue.get("state") == "open" and "pull_request" not in issue,
            "Unauthorized or closed request")
    body = issue.get("body")
    require(isinstance(body, str) and len(body) <= 512, "Request size")
    obj = json.loads(body)
    require(type(obj) is dict and set(obj) == {"schema", "source", "route", "reason"}
            and type(obj["schema"]) is int and obj["schema"] == 1, "Request schema")
    require(type(obj["source"]) is str and re.fullmatch(r"[0-9a-f]{40}", obj["source"]),
            "Exact source SHA required")
    require(type(obj["route"]) is str and obj["route"] in ROUTES, "Unknown cloud route")
    require(obj["reason"] == ROUTES[obj["route"]][1], "Route reason mismatch")
    require(body == json.dumps(obj, sort_keys=True, separators=(",", ":")), "Noncanonical request")
    return obj


def dispatch(event, api, attempt, sleep=time.sleep):
    require(attempt == "1", "Replay refused; inspect the original run")
    require(event.get("action") == "opened" and event.get("sender", {}).get("id") == OWNER
            and event.get("repository", {}).get("full_name") == REPO, "Unauthorized event")
    issue = event["issue"]
    n = issue.get("number")
    require(type(n) is int and 0 < n < 10**9, "Invalid issue number")
    job = parse(issue)
    path = "/issues/" + str(n)
    current = api(path)
    require(current.get("number") == n and parse(current) == job, "Request changed")
    sha = job["source"]
    ref = "ci/cloud/" + sha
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
    current = api(path)
    require(current.get("number") == n and parse(current) == job, "Request changed before dispatch")
    check_ref()
    # Exactly one POST. A timeout or ambiguous result is never retried.
    result = api("/actions/workflows/" + str(wid) + "/dispatches",
                 {"ref": ref, "return_run_details": True})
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
            "run_id": run_id, "issue": n}


def main():
    require(os.environ.get("GITHUB_REPOSITORY") == REPO, "Repository mismatch")
    require(os.environ.get("GITHUB_EVENT_NAME") == "issues", "Event mismatch")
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
    report = dispatch(event, api, os.environ.get("GITHUB_RUN_ATTEMPT"))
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
