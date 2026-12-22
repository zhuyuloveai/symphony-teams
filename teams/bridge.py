import hashlib
import hmac
import json
import os
import re
import subprocess
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

BASE = Path.home() / "jobs"
ROLE = os.environ["ROLE"]
if ROLE not in ("live", "shadow"):
    raise ValueError("invalid employee mode")


def save(path, obj):
    temp = path.with_name("." + uuid.uuid4().hex)
    with temp.open("x") as f:
        json.dump(obj, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class MissingReceipt(RuntimeError):
    pass


def cli(*args):
    r = subprocess.run(
        ["icode-teams", "business", *args, "--json"],
        check=False,
        capture_output=True,
        text=True,
        timeout=25,
    )
    if r.stdout.strip():
        response = json.loads(r.stdout)
        code = (response.get("error") or {}).get("code")
        if code == "not-found" and "operation.get" in args:
            raise MissingReceipt("not committed")
        if code == "permission-denied":
            save(Path.home() / "permission-blocked", {"action": args[0]})
            raise PermissionError("Teams permission denied")
    if r.returncode or not r.stdout.strip():
        raise RuntimeError(
            f"Teams CLI rejected {args[0]} {args[1]} (exit {r.returncode})"
        )
    if response["status"] != "ok":
        raise RuntimeError(response["status"])
    return response["value"]


def identity():
    a = cli("account", "status")["account"]
    if not a or a["username"] != os.environ["ACCOUNT"]:
        raise RuntimeError("wrong Teams account")
    return a["userId"]


def context(job, states):
    if ROLE != "live":
        raise PermissionError("shadow has no project access")
    s = job["scope"]
    c = cli(
        "collaboration",
        "task",
        "read",
        "--kind",
        "node.context.get",
        "--project",
        s["projectId"],
        "--task",
        s["taskId"],
        "--node",
        s["nodeId"],
    )
    n, t = c["node"], c["task"]
    if (
        c["subject"] != identity()
        or n["ownerId"] != c["subject"]
        or not n["active"]
        or n["round"]["state"] not in states
        or n["round"]["roundId"] != job["roundId"]
        or t["status"] in ["cancelled", "completed"]
        or t["requirementRevision"] != job["requirementRevision"]
        or t["flowRevision"] != job["flowRevision"]
        or t["title"] != job["title"]
        or c["requirement"]["goal"] != job["goal"]
        or c["requirement"].get("scope", "") != job.get("scopeText", "")
        or (
            job.get("automatic")
            and any(
                c["work"].get(k)
                for k in (
                    "materials",
                    "sourceLinks",
                    "upstreamMaterials",
                    "upstreamResults",
                    "recentProgress",
                )
            )
        )
        or c["requirement"]["completionCriteria"] != job["criteria"]
    ):
        raise RuntimeError("assignment or input changed")
    return c


def write(job, action, fields, expected=None):
    if ROLE != "live" or action not in (
        "node.start",
        "result.submit",
        "node.action.request",
    ):
        raise PermissionError("action unavailable")
    data = {"scope": job["scope"], "input": fields}
    if expected:
        data["expected"] = expected
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
    key = hashlib.sha256((job["id"] + action + payload).encode()).hexdigest()
    folder = BASE / job["id"]
    receipt = folder / (action + ".receipt")
    intent = folder / (action + ".intent")
    if receipt.exists():
        return json.loads(receipt.read_text())
    if intent.exists():
        saved = json.loads(intent.read_text())
        key, payload = saved["key"], saved["payload"]
        if json.loads(payload)["input"] != fields:
            raise RuntimeError("different payload on replay")
        try:
            previous = cli(
                "collaboration",
                "task",
                "read",
                "--kind",
                "operation.get",
                "--project",
                job["scope"]["projectId"],
                "--input",
                json.dumps({"input": {"operationId": key}}),
            )
        except MissingReceipt:
            previous = None
        if previous is not None:
            if (
                previous.get("state") != "committed"
                or previous.get("operationId") != key
            ):
                raise RuntimeError("invalid receipt")
            save(receipt, previous)
            return previous
        if saved["attempts"] >= 3:
            raise RuntimeError("write retries exhausted")
    else:
        saved = {"key": key, "payload": payload, "attempts": 0}
    saved["attempts"] += 1
    save(intent, saved)
    result = cli(
        "collaboration",
        "task",
        "write",
        "--kind",
        action,
        "--operation-id",
        key,
        "--input",
        payload,
    )
    if result["state"] != "committed":
        raise RuntimeError("uncommitted write")
    save(receipt, result)
    return result


def revision(c):
    return {
        "taskRevision": c["task"]["revision"],
        "nodeRevision": c["node"]["revision"],
        "roundId": c["node"]["round"]["roundId"],
    }


def begin(job):
    if (Path.home() / "permission-blocked").exists() or (
        Path.home() / "auth-blocked"
    ).exists():
        raise PermissionError("worker suspended")
    identity()
    if ROLE == "live":
        folder = BASE / job["id"]
        resumed = (folder / "node.start.intent").exists()
        c = context(job, ["pending", "in-progress"] if resumed else ["pending"])
        write(job, "node.start", {}, revision(c))


def issue(folder):
    if not (folder / "ready").is_file():
        return None
    j = json.loads((folder / "input.json").read_text())
    if (
        folder.name != j["id"]
        or hashlib.sha256(j["evidence"].encode()).hexdigest() != j["digest"]
    ):
        raise ValueError("invalid snapshot")
    if (folder / "answer.json").is_file():
        state = "Done"
    elif (folder / "failed.json").exists() or (folder / "paused").exists():
        state = "Cancelled"
    elif (folder / "claimed").exists():
        state = (
            "In Progress"
            if time.time() - (folder / "claimed").stat().st_mtime < 3700
            else "Cancelled"
        )
    elif (
        (Path.home() / "auth-blocked").exists()
        or (Path.home() / "permission-blocked").exists()
        or not (Path(os.environ["CODEX_HOME"]) / "auth.json").is_file()
        or not (Path.home() / "online").exists()
        or time.time() - (Path.home() / "online").stat().st_mtime > 180
    ):
        return None
    else:
        state = "Todo"
    return {
        "id": j["id"],
        "identifier": j["id"],
        "title": j["id"],
        "state": {"name": state},
        "description": j["digest"],
        "priority": 2,
        "labels": {"nodes": []},
        "inverseRelations": {"nodes": []},
    }


class Handler(BaseHTTPRequestHandler):
    def respond(self, code, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.respond(
            200 if self.path == "/health" else 404, {"employee": os.environ["EMPLOYEE"]}
        )

    def do_POST(self):
        if self.path != "/graphql" or not hmac.compare_digest(
            self.headers.get("Authorization", ""), os.environ["LINEAR_API_KEY"]
        ):
            return self.respond(403, {})
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size < 16384:
                return self.respond(400, {})
            req = json.loads(self.rfile.read(size))
            v = req["variables"]
            m = re.match(
                r"^\s*query (SymphonyLinearPoll|SymphonyLinearIssuesById)\(",
                req["query"],
            )
            if not m or v["projectSlug"] != "teams-pilot":
                return self.respond(403, {})
            nodes = []
            for folder in sorted(BASE.glob("TS-*")):
                if not re.fullmatch(r"TS-[0-9a-f]{24}", folder.name):
                    continue
                if "ids" in v and folder.name not in v["ids"]:
                    continue
                row = issue(folder)
                if row and ("ids" in v or row["state"]["name"] in v["stateNames"]):
                    nodes.append(row)
            start = int(v.get("after") or 0)
            stop = start + v["first"]
            page = {"hasNextPage": stop < len(nodes), "endCursor": str(stop)}
            self.respond(
                200,
                {"data": {"issues": {"nodes": nodes[start:stop], "pageInfo": page}}},
            )
        except (KeyError, TypeError, ValueError, OSError, AttributeError) as exc:
            print("Tracker failed", type(exc).__name__, str(exc)[:160], flush=True)
            self.respond(503, {"errors": [{"message": "Teams bridge unavailable"}]})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["begin"]:
        folder = BASE / Path.cwd().name
        if not re.fullmatch("TS-[a-f0-9]{24}", folder.name):
            raise ValueError("unexpected job directory")
        begin(json.loads((folder / "input.json").read_text()))
        sys.exit(0)
    HTTPServer(("127.0.0.1", 4110), Handler).serve_forever()
