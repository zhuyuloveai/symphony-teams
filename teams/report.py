import json
import sys
from datetime import datetime
from pathlib import Path


def stats(folder):
    path = folder / "answer.json"
    if not path.exists():
        return {"state": "paused" if (folder / "paused").exists() else "waiting"}
    data = json.loads(path.read_text())
    elapsed = datetime.fromisoformat(data["finishedAt"]) - datetime.fromisoformat(
        data["startedAt"]
    )
    return {
        "state": data["status"],
        "seconds": round(elapsed.total_seconds(), 2),
        "tokens": data["usage"]["totalTokens"] if data["usage"] else None,
        "model": data["model"],
        "effort": data["effort"],
        "reads": data.get("reads"),
        "retries": len(list(folder.glob("try-*"))),
    }


def report(root):
    live = root / "state/de-001"
    shadow = root / "state/de-002"
    for entry in sorted((root / "exchange").glob("TS-*.json")):
        data = json.loads(entry.read_text())
        row = {
            "task": data["title"],
            "mode": data["mode"],
            "shadow": stats(shadow / "jobs" / entry.stem),
        }
        if data["mode"] == "paired":
            folder = live / "jobs" / entry.stem
            row["live"] = stats(folder)
            row["submittedForReview"] = (folder / "delivered.json").exists()
        else:
            track = json.loads((live / "comparisons" / entry.name).read_text())
            row["human"] = {
                k: track.get(k)
                for k in [
                    "observedStart",
                    "firstResultAt",
                    "state",
                    "reworks",
                    "closed",
                ]
            }
            if track.get("firstResultAt") and track.get("closed") != "changed":
                elapsed = (
                    datetime.fromisoformat(track["firstResultAt"])
                    - datetime.fromisoformat(track["observedStart"])
                ).total_seconds()
                if elapsed >= 0:
                    row["human"]["elapsedEstimateSeconds"] = round(elapsed, 2)
        yield row


if __name__ == "__main__":
    print(json.dumps(list(report(Path(sys.argv[1]))), ensure_ascii=False, indent=2))
