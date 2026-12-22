import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["ROLE"] = "shadow"
import bridge
import deliver
import dispatch
import repo
import worker
from test_bridge import fixture


class TestOperations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        for module in (worker, bridge):
            m = patch.object(module, "BASE", self.base)
            m.start()
            self.addCleanup(m.stop)
        self.job, self.snap = dispatch.build(fixture(), "证据")
        self.folder = self.base / self.job["id"]

    def test_no_duplicates_after_reboot(self):
        worker.enqueue(self.job)
        worker.manage()
        self.assertTrue((self.folder / "ready").exists())
        bridge.save(self.folder / "answer.json", {"status": "completed"})
        bridge.save(self.folder / "delivered.json", {})
        worker.enqueue(self.job)
        with (
            patch.object(worker, "ROLE", "live"),
            patch.object(worker, "deliver") as send,
        ):
            worker.manage()
            send.assert_not_called()

    def test_daily_quota(self):
        for i in range(7):
            worker.enqueue({**self.job, "id": f"TS-{i:024x}"})
        self.assertEqual(len(list(self.base.glob("*/input.json"))), 5)
        worker.manage()
        self.assertEqual(len(list(self.base.glob("*/ready"))), 1)

    def test_resume_once_then_limit(self):
        worker.enqueue(self.job)
        worker.manage()
        (self.folder / "first-start").touch()
        with patch.object(worker, "BOOT", time.time() + 100):
            for i in range(3):
                (self.folder / "claimed").mkdir()
                worker.manage()
        self.assertTrue((self.folder / "paused").exists())
        self.assertEqual(len(list(self.folder.glob("try-*"))), 2)

    def test_durable_operation(self):
        self.folder.mkdir()
        with (
            patch.object(bridge, "ROLE", "live"),
            patch.object(
                bridge,
                "cli",
                side_effect=[
                    RuntimeError("timeout"),
                    bridge.MissingReceipt(),
                    {"state": "committed"},
                ],
            ) as call,
        ):
            with self.assertRaises(RuntimeError):
                bridge.write(self.job, "node.start", {}, {"nodeRevision": 3})
            bridge.write(self.job, "node.start", {}, {"nodeRevision": 4})
            bridge.write(self.job, "node.start", {}, {"nodeRevision": 5})
            self.assertEqual(call.call_count, 3)
            self.assertEqual(call.call_args_list[0], call.call_args_list[2])

    def test_shadow_cannot_deliver(self):
        with self.assertRaises(PermissionError):
            deliver.deliver(self.folder)

    def test_human_shadow(self):
        src = fixture()
        src["node"]["ownerId"] = "human"
        src["node"]["round"]["state"] = "in-progress"
        _, snap = dispatch.build(src, "材料", True)
        self.assertNotIn("scope", snap)
        self.assertNotIn("human", json.dumps(snap))
        src["work"]["recentProgress"] = [{"text": "解答"}]
        with self.assertRaises(RuntimeError):
            dispatch.build(src, "材料", True)

    def test_scope_limited_reads(self):
        root = self.base / "repo"
        root.mkdir()
        (root / "x.md").write_text("示例内容")
        (root / "auth.json").write_text("{}")
        (root / "evil.md").symlink_to("/etc/passwd")
        with patch.object(repo, "ROOT", root):
            self.assertEqual(repo.read("x.md", 1), ["1: 示例内容"])
            self.assertTrue(repo.lookup("示例"))
            for name in ["../outside.md", "auth.json", "evil.md", "/etc/passwd"]:
                with self.assertRaises(ValueError):
                    repo.read(name, 1)

    def test_shadow_only_receives_tagged(self):
        src = fixture()
        src["task"].update(purpose="ordinary", typeKey="default", labels=[])
        src["node"]["ownerId"] = "human"
        src["node"]["round"]["state"] = "in-progress"
        src["task"]["updatedAt"] = "2026-01-01T00:00:00Z"
        src["node"]["round"]["roundNo"] = 1
        (self.base / "comparisons").mkdir()
        version = self.base / "version"
        version.write_text("abc")
        with (
            patch.object(worker, "read", return_value=src),
            patch.object(worker, "HOME", self.base),
            patch.object(worker, "QUEUE", self.base),
            patch.object(worker, "REVISION", version),
        ):
            worker.publish(src["task"], "n", True)
            self.assertFalse(list(self.base.glob("TS-*.json")))
            src["task"]["labels"] = ["AI影子"]
            worker.publish(src["task"], "n", True)
            self.assertEqual(len(list(self.base.glob("TS-*.json"))), 1)
            self.assertFalse(list(self.base.glob("*/input.json")))

    def test_missing_local_receipt_after_remote_commit(self):
        self.folder.mkdir()
        with (
            patch.object(bridge, "ROLE", "live"),
            patch.object(bridge, "cli", side_effect=RuntimeError("timeout")),
            self.assertRaises(RuntimeError),
        ):
            bridge.write(self.job, "node.start", {})
        intent = json.loads((self.folder / "node.start.intent").read_text())
        with (
            patch.object(bridge, "ROLE", "live"),
            patch.object(
                bridge,
                "cli",
                return_value={"operationId": intent["key"], "state": "committed"},
            ) as cli,
        ):
            bridge.write(self.job, "node.start", {})
            self.assertEqual(cli.call_count, 1)
            self.assertIn("operation.get", cli.call_args.args)
            self.assertNotIn("write", cli.call_args.args)

    def test_unverified_output_stays_local(self):
        worker.enqueue(self.job)
        (self.folder / "node.start.receipt").touch()
        bridge.save(
            self.folder / "answer.json",
            {
                "status": "completed",
                "answer": "No source reads, cannot verify this.",
                "model": "gpt-6.3-astra",
                "effort": "medium",
                "reads": 0,
            },
        )
        with (
            patch.object(deliver, "ROLE", "live"),
            patch.object(deliver, "write") as send,
        ):
            deliver.deliver(self.folder)
            send.assert_not_called()
        self.assertTrue((self.folder / "paused").exists())

    def test_only_pending_assigned_work(self):
        t = {
            "taskId": "t",
            "purpose": "ordinary",
            "typeKey": "default",
            "personalWork": {
                "actions": [
                    {"kind": k, "nodeId": k}
                    for k in ["review", "continue", "confirm", "start", "assess"]
                ]
            },
        }
        with (
            patch.object(worker, "ROLE", "live"),
            patch.object(worker, "pages", side_effect=[[t], []]),
            patch.object(worker, "publish") as publish,
        ):
            worker.discover("me")
            publish.assert_called_once_with(t, "start", False)
