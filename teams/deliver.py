import hashlib
import json
import re
import sys

from bridge import BASE, ROLE, context, revision, write

if ROLE != "live" or not re.fullmatch("TS-[a-f0-9]{24}", sys.argv[1]):
    raise PermissionError("requires live employee and approved job")
folder = BASE / sys.argv[1]
job = json.loads((folder / "input.json").read_text())
a = json.loads((folder / "answer.json").read_text())
answer = a["answer"]
if (
    job["id"] != folder.name
    or not answer.strip()
    or a["status"] != "completed"
    or hashlib.sha256(answer.encode()).hexdigest() != sys.argv[2]
):
    raise ValueError("unreviewed result")
c = context(job, ["in-progress"])
fields = {k: job[k] for k in ("roundId", "requirementRevision", "flowRevision")}
result = write(
    job, "result.submit", dict(fields, text=answer, resultId=job["id"] + "-result")
)
print("Submitted", result["state"], flush=True)
request = write(
    job,
    "node.action.request",
    {
        "kind": "complete",
        "requestId": job["id"] + "-accept",
        "reason": "验收清单已交付，请任务负责人核对。",
        "resultRefs": [{"resultId": result["data"]["reference"]["id"], "version": 1}],
    },
    revision(c),
)
print("Requested review", request["state"])
