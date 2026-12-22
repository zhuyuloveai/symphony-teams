import hashlib
import json
import re

from bridge import ROLE, context, revision, save, write


def deliver(folder):
    if ROLE != "live" or not re.fullmatch("TS-[a-f0-9]{24}", folder.name):
        raise PermissionError("only live can deliver")
    job = json.loads((folder / "input.json").read_text())
    a = json.loads((folder / "answer.json").read_text())
    answer = a["answer"]
    if (
        not job.get("automatic")
        or job["id"] != folder.name
        or not (folder / "node.start.receipt").exists()
        or a["status"] != "completed"
        or a["model"] != "gpt-6.3-astra"
        or a["effort"] != "medium"
        or not a.get("reads")
        or not 20 <= len(answer) <= 12000
        or "[需人工处理]" in answer
        or re.search(
            r"(?i)(?:sk-[a-z0-9_-]{20,}|github_pat_|gh[pousr]_[\w-]{20,}|bearer\s+\S{12,}|-----BEGIN .*PRIVATE KEY)",
            answer,
        )
    ):
        save(folder / "paused", {"reason": "manual review required"})
        return
    if not (folder / "node.action.request.receipt").exists():
        c = context(job, ["in-progress"])
        fields = {k: job[k] for k in ("roundId", "requirementRevision", "flowRevision")}
        result = write(
            job,
            "result.submit",
            {**fields, "text": answer, "resultId": job["id"] + "-result"},
        )
        write(
            job,
            "node.action.request",
            {
                "kind": "complete",
                "requestId": job["id"] + "-accept",
                "reason": "只读调研成果已交付，请任务负责人验收。",
                "resultRefs": [
                    {"resultId": result["data"]["reference"]["id"], "version": 1}
                ],
            },
            revision(c),
        )
    save(
        folder / "delivered.json",
        {
            "digest": hashlib.sha256(answer.encode()).hexdigest(),
            "status": "pending-review",
        },
    )
    print("AUTOMATIC_DELIVERY", folder.name, "committed", flush=True)
