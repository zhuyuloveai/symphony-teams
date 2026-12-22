import hashlib
import json


def build(context, evidence, human=False):
    t, n = context["task"], context["node"]
    if (
        (not n["ownerId"] or (context["subject"] == n["ownerId"]) == human)
        or not n["active"]
        or n["round"]["state"] != ("in-progress" if human else "pending")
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
        "scopeText": context["requirement"].get("scope", ""),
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
