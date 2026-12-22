import datetime
import json
import os
import subprocess
import time
from pathlib import Path

from bridge import BASE, ROLE, cli, identity, save
from deliver import deliver
from dispatch import build

HOME = Path.home()
ONLINE = HOME / "online"
QUEUE = Path("/exchange")
DAY = datetime.timezone(datetime.timedelta(hours=8))
LIMIT = 5
REVISION = Path("/source/REVISION")
BOOT = time.time()


def read(action, task=None, node=None, **fields):
    if ROLE != "live":
        raise PermissionError("shadow cannot query project")
    args = [
        "collaboration",
        "task",
        "read",
        "--kind",
        action,
        "--project",
        os.environ["TEAMS_PROJECT"],
    ]
    if task:
        args.extend(["--task", task])
    if node:
        args.extend(["--node", node])
    return cli(*args, "--input", json.dumps({"input": fields}))


def pages(**filters):
    while True:
        page = read("task.list", **filters)
        yield from page["tasks"]
        if not page["hasMore"]:
            break
        filters["cursor"] = page["nextCursor"]


def today():
    return datetime.datetime.now(DAY).date().isoformat()


def capacity():
    return (
        sum(
            1
            for p in BASE.glob("TS-*/input.json")
            if json.loads(p.read_text()).get("day") == today()
        )
        < LIMIT
    )


def enqueue(job):
    folder = BASE / job["id"]
    if (folder / "input.json").exists() or not capacity():
        return
    folder.mkdir(exist_ok=True)
    save(
        folder / "input.json",
        {**job, "automatic": True, "day": today(), "queuedAt": time.time()},
    )
    print("ENQUEUED", folder.name)


def publish(task, node, human):
    c = read("node.context.get", task["taskId"], node)
    t = c["task"]
    if (
        t["purpose"] != "ordinary"
        or t["typeKey"] != "default"
        or t["status"] in ("completed", "cancelled")
        or (human and "AI影子" not in t["labels"])
    ):
        return
    version = REVISION.read_text().strip()
    try:
        job, snapshot = build(c, "只读 Teams 代码版本 " + version, human)
    except RuntimeError as e:
        print("SKIP", str(e))
        return
    if not job["goal"].strip() or not job["criteria"].strip():
        return
    if not human:
        enqueue(job)
    if human or "AI双跑" in t["labels"]:
        path = QUEUE / (job["id"] + ".json")
        if not path.exists():
            save(
                path,
                {
                    **snapshot,
                    "mode": "human" if human else "paired",
                    "captured": time.time(),
                },
            )
        if human:
            track = HOME / "comparisons" / (job["id"] + ".json")
            if not track.exists():
                save(
                    track,
                    {
                        "scope": job["scope"],
                        "roundId": job["roundId"],
                        "revision": job["requirementRevision"],
                        "observedStart": t["updatedAt"],
                        "owner": c["node"]["ownerId"],
                        "round": c["node"]["round"]["roundNo"],
                        "observedAt": time.time(),
                    },
                )
            print("SHADOW_INPUT", job["id"])


def discover(subject):
    if ROLE == "shadow":
        for p in sorted(QUEUE.glob("TS-*.json"), key=lambda path: path.stat().st_mtime):
            if not (BASE / p.stem / "input.json").exists() and capacity():
                job = json.loads(p.read_text())
                if job["id"] != p.stem or "scope" in job:
                    raise ValueError("bad shadow snapshot")
                enqueue(job)
        return
    if capacity():
        for t in pages(participantId=subject, includePersonalWork=True, limit=20):
            if t["purpose"] != "ordinary" or t["typeKey"] != "default":
                continue
            for a in t["personalWork"]["actions"]:
                if a["kind"] == "start" and capacity():
                    publish(t, a["nodeId"], False)
    for t in pages(status="in-progress", purpose="ordinary", limit=200):
        if (
            "AI影子" not in t["labels"]
            or t["typeKey"] != "default"
            or t["summary"]["resultCount"]
        ):
            continue
        if subject in t["activeNodeOwnerIds"]:
            continue
        for n in read("node.list", t["taskId"], state="in-progress", limit=200)[
            "nodes"
        ]:
            if n.get("ownerId") and n["ownerId"] != subject:
                publish(t, n["nodeId"], True)


def observe():
    for p in (HOME / "comparisons").glob("TS-*.json"):
        data = json.loads(p.read_text())
        if data.get("closed") or time.time() - data["observedAt"] < 120:
            continue
        s = data["scope"]
        c = read("node.get", s["taskId"], s["nodeId"])
        n, t = c["node"], c["task"]
        if (
            t["requirementRevision"] != data["revision"]
            or n["ownerId"] != data["owner"]
            or "AI影子" not in t["labels"]
        ):
            data["closed"] = "changed"
        else:
            data["reworks"] = max(0, n["round"]["roundNo"] - data["round"])
            data["state"] = n["round"]["state"]
            if "firstResultAt" not in data:
                page = read(
                    "content.list",
                    s["taskId"],
                    kind="result",
                    nodeId=s["nodeId"],
                    actorId=data["owner"],
                    limit=1,
                    order="oldest",
                )
                if page["content"]:
                    item = page["content"][0]
                    data["firstResultAt"] = item["createdAt"]
            if data["state"] in ("completed", "not-applicable") or t["status"] in (
                "completed",
                "cancelled",
            ):
                data["closed"] = t["status"]
        data["observedAt"] = time.time()
        save(p, data)


def blocked(folder, reason):
    print("ATTENTION", folder.name, reason)
    save(folder / "paused", {"reason": reason})


def manage():
    running = False
    for folder in sorted(BASE.glob("TS-*"), key=lambda p: p.stat().st_mtime):
        if (
            not (folder / "input.json").is_file()
            or (folder / "paused").exists()
            or (folder / "delivered.json").exists()
        ):
            continue
        job = json.loads((folder / "input.json").read_text())
        if not job.get("automatic"):
            continue
        if (folder / "answer.json").is_file():
            if ROLE == "live":
                try:
                    deliver(folder)
                except (RuntimeError, subprocess.TimeoutExpired) as exc:
                    tries = folder / "delivery-errors"
                    count = json.loads(tries.read_text()) + 1 if tries.exists() else 1
                    save(tries, count)
                    print("DELIVERY_ERROR", folder.name, str(exc)[:90])
                    if count >= 3 or str(exc) == "assignment or input changed":
                        blocked(folder, "delivery needs review")
            continue
        claim = folder / "claimed"
        failure = folder / "failed.json"
        if claim.exists():
            age = time.time() - claim.stat().st_mtime
            first = folder / "first-start"
            if not first.exists():
                if age < 10:
                    running = True
                    continue
                save(first, claim.stat().st_mtime)
            if time.time() - first.stat().st_mtime >= 3600:
                blocked(folder, "timeout")
                continue
            if not failure.exists() and claim.stat().st_mtime >= BOOT:
                running = True
                continue
            if failure.exists() and time.time() - failure.stat().st_mtime < 30:
                running = True
                continue
            if len(list(folder.glob("try-*"))) >= 2:
                blocked(folder, "retry limit")
                continue
            attempt = folder / ("try-" + str(len(list(folder.glob("try-*"))) + 1))
            attempt.mkdir()
            for name in ("attempt.json", "failed.json", "claimed"):
                if (folder / name).exists():
                    (folder / name).rename(attempt / name)
            print("RETRY", folder.name, round(age))
        if (folder / "ready").exists():
            running = True
    if not running:
        for path in sorted(
            BASE.glob("TS-*/input.json"), key=lambda p: p.stat().st_mtime
        ):
            folder = path.parent
            if not json.loads(path.read_text()).get("automatic") or any(
                (folder / n).exists()
                for n in ("answer.json", "claimed", "paused", "ready")
            ):
                continue
            save(folder / "ready", True)
            break


def authorized():
    result = subprocess.run(
        ["/opt/codex/codex", "login", "status"],
        timeout=15,
        capture_output=True,
        check=False,
    )
    return (
        result.returncode == 0
        and b"Logged in using ChatGPT" in result.stderr + result.stdout
        and not (HOME / "auth-blocked").exists()
    )


def main():
    (HOME / "comparisons").mkdir(exist_ok=True)
    poll = 0
    while True:
        (HOME / "heartbeat").touch()
        try:
            if (HOME / "permission-blocked").exists() or (
                HOME / "auth-blocked"
            ).exists():
                ONLINE.unlink(missing_ok=True)
                print("WORKER_UNAVAILABLE authorization suspended")
                time.sleep(30)
                continue
            if time.monotonic() >= poll:
                poll = time.monotonic() + 30
                if not authorized():
                    raise RuntimeError("ChatGPT authorization required")
                subject = identity()
                discover(subject)
                if ROLE == "live":
                    observe()
                ONLINE.touch()
                print("POLL_OK", ROLE, int(time.time()))
            if ONLINE.exists():
                manage()
        except (
            RuntimeError,
            OSError,
            ValueError,
            KeyError,
            subprocess.TimeoutExpired,
        ) as exc:
            ONLINE.unlink(missing_ok=True)
            print("WORKER_UNAVAILABLE", type(exc).__name__, str(exc)[:100])
        time.sleep(5)


if __name__ == "__main__":
    main()
