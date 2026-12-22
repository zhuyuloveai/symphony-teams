import hashlib
import json
import subprocess
import sys
from pathlib import Path


def execute(*args, data=None):
    return subprocess.run(args, input=data, capture_output=True, check=True).stdout


def build(context, evidence):
    t, n = context["task"], context["node"]
    if (
        context["subject"] != n["ownerId"]
        or not n["active"]
        or n["round"]["state"] != "pending"
    ):
        raise RuntimeError("expected a pending node assigned to the live employee")
    work = context["work"]
    if any(
        work.get(k)
        for k in (
            "materials",
            "upstreamMaterials",
            "upstreamResults",
            "sourceLinks",
            "recentProgress",
        )
    ):
        raise RuntimeError(
            "only standalone tasks without additional context are supported"
        )
    snap = {
        "title": t["title"],
        "goal": context["requirement"]["goal"],
        "criteria": context["requirement"]["completionCriteria"],
        "evidence": evidence,
        "digest": hashlib.sha256(evidence.encode()).hexdigest(),
    }
    scope = {"projectId": t["projectId"], "taskId": t["taskId"], "nodeId": n["nodeId"]}
    bound = {
        "scope": scope,
        "roundId": n["round"]["roundId"],
        "requirementRevision": t["requirementRevision"],
        "flowRevision": t["flowRevision"],
    }
    snap["id"] = (
        "TS-"
        + hashlib.sha256(json.dumps(bound, sort_keys=True).encode()).hexdigest()[:24]
    )
    return {**snap, **bound}, snap


def main():
    project, task, node, source = sys.argv[1:]
    for employee in ("de-001", "de-002"):
        execute(
            "docker",
            "exec",
            "-e",
            "CODEX_HOME=/run/codex",
            "symphony-" + employee,
            "/opt/codex/codex",
            "login",
            "status",
        )
    raw = execute(
        "docker",
        "exec",
        "symphony-de-001",
        "icode-teams",
        "business",
        "collaboration",
        "task",
        "read",
        "--kind",
        "node.context.get",
        "--project",
        project,
        "--task",
        task,
        "--node",
        node,
        "--json",
    )
    r = json.loads(raw)
    if r["status"] != "ok":
        raise RuntimeError("context read failed")
    content = Path(source).read_text()
    if not 0 < len(content.encode()) <= 40000:
        raise ValueError("invalid evidence size")
    a, b = build(r["value"], content)
    for employee, job in (("de-001", a), ("de-002", b)):
        execute(
            "docker",
            "exec",
            "-i",
            "symphony-" + employee,
            "sh",
            "-ec",
            'umask 077; cd "$HOME/jobs"; mkdir "$1"; cat >"$1/input.json"',
            "sh",
            job["id"],
            data=json.dumps(job, ensure_ascii=False).encode(),
        )
    print(a["id"], a["digest"], flush=True)
    for employee in ("de-001", "de-002"):
        execute(
            "docker",
            "exec",
            "symphony-" + employee,
            "touch",
            "/home/node/jobs/" + a["id"] + "/ready",
        )


if __name__ == "__main__":
    main()
