import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["ROLE"] = "shadow"
import bridge
import dispatch


def fixture():
    return {
        "subject": "a",
        "task": {
            "taskId": "t",
            "projectId": "p",
            "title": "双实例验收",
            "revision": 7,
            "requirementRevision": 3,
            "flowRevision": 2,
            "status": "in-progress",
        },
        "node": {
            "nodeId": "n",
            "ownerId": "a",
            "revision": 4,
            "active": True,
            "round": {"state": "pending", "roundId": "r"},
        },
        "work": {},
        "requirement": {"goal": "给出操作", "completionCriteria": "有依据"},
    }


class TestBridge(unittest.TestCase):
    def test_shadow_is_independent(self):
        a, b = dispatch.build(fixture(), "材料")
        self.assertNotIn("scope", b)
        self.assertNotIn("roundId", b)
        self.assertEqual(a["digest"], b["digest"])
        self.assertEqual(a["id"], b["id"])
        with (
            patch.object(bridge, "identity", return_value="b"),
            patch.object(bridge, "cli") as cli,
        ):
            bridge.begin(b)
            with self.assertRaises(PermissionError):
                bridge.write(a, "result.submit", {})
            cli.assert_not_called()

    def test_live_admission(self):
        src = fixture()
        job, _ = dispatch.build(src, "材料")
        with (
            patch.object(bridge, "ROLE", "live"),
            patch.object(bridge, "identity", return_value="a"),
            patch.object(bridge, "cli", return_value=src),
            patch.object(bridge, "write") as write,
        ):
            bridge.begin(job)
            write.assert_called_once_with(
                job,
                "node.start",
                {},
                {"taskRevision": 7, "nodeRevision": 4, "roundId": "r"},
            )
            src["node"]["ownerId"] = "b"
            with self.assertRaises(RuntimeError):
                bridge.begin(job)
            src["node"]["ownerId"] = "a"
            src["task"]["flowRevision"] += 1
            with self.assertRaises(RuntimeError):
                bridge.begin(job)
            self.assertEqual(write.call_count, 1)

    def test_no_self_approval(self):
        with patch.object(bridge, "ROLE", "live"):
            for action in ["node.complete", "node.action.decide", "node.assign"]:
                with self.assertRaises(PermissionError):
                    bridge.write({}, action, {})

    def test_fail_closed_and_no_redispatch(self):
        a, _ = dispatch.build(fixture(), "完整中文快照")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / a["id"]
            folder.mkdir()
            (folder / "ready").touch()
            (folder / "input.json").write_text(json.dumps(a))
            (folder / "answer.json").touch()
            self.assertEqual(bridge.issue(folder)["state"]["name"], "Done")
            a["evidence"] = "改变"
            (folder / "input.json").write_text(json.dumps(a))
            with self.assertRaises(ValueError):
                bridge.issue(folder)

    def test_no_incomplete_context(self):
        src = fixture()
        src["work"]["upstreamResults"] = [{"text": "other answer"}]
        with self.assertRaises(RuntimeError):
            dispatch.build(src, "text")
