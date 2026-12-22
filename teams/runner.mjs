import fs from "node:fs";
import path from "node:path";
import { spawn, execFileSync } from "node:child_process";
import { createInterface } from "node:readline";
import { randomUUID } from "node:crypto";
const job = path.basename(process.cwd());
if (!/^TS-[a-f0-9]{24}$/.test(job)) throw Error("Unexpected workspace");
const dir = path.join(process.env.HOME, "jobs", job);
const startedAt = new Date().toISOString();
const save = (key, value) => {
  const target = path.join(dir, key);
  const temp = target + "." + randomUUID();
  fs.writeFileSync(temp, JSON.stringify(value, null, 2), {
    mode: 0o600,
    flag: "wx",
    flush: true,
  });
  fs.renameSync(temp, target);
};
fs.mkdirSync(path.join(dir, "claimed"));
save("attempt.json", { startedAt, employee: process.env.EMPLOYEE });
try {
  execFileSync("/usr/bin/python3", ["/bridge/bridge.py", "begin"], {
    timeout: 90000,
  });
} catch (error) {
  save("failed.json", { startedAt, status: "admission-failed" });
  throw error;
}
const model = "gpt-6.3-astra";
const effort = "medium";
const proc = spawn(
  "/opt/codex/codex",
  [
    "-c",
    'model="' + model + '"',
    "-c",
    'model_reasoning_effort="' + effort + '"',
    "-c",
    'web_search="disabled"',
    "--disable",
    "shell_tool",
    "--disable",
    "plugins",
    "--disable",
    "multi_agent",
    "app-server",
  ],
  {
    stdio: ["pipe", "pipe", "inherit"],
    env: {
      HOME: process.env.CODEX_HOME,
      CODEX_HOME: process.env.CODEX_HOME,
      PATH: "/opt/codex:/usr/local/bin:/usr/bin:/bin",
      LANG: "C.UTF-8",
    },
  },
);
const input = createInterface({ input: process.stdin });
input.on("line", (line) => {
  const req = JSON.parse(line);
  if (req.method === "thread/start") {
    req.params.dynamicTools = [];
    req.params.model = model;
    req.params.ephemeral = true;
  }
  if (req.method === "turn/start") {
    req.params.effort = effort;
    const snapshot = JSON.parse(
      fs.readFileSync(path.join(dir, "input.json"), "utf8"),
    );
    const instruction = fs.readFileSync("/bridge/instruction.md", "utf8");
    req.params.input[0].text = [
      instruction,
      snapshot.title,
      snapshot.goal,
      snapshot.criteria,
      snapshot.evidence,
    ].join("\n\n");
  }
  proc.stdin.write(JSON.stringify(req) + "\n");
});
input.on("close", () => proc.stdin.end());
let final, usage, actual, turnId;
const out = createInterface({ input: proc.stdout });
out.on("line", (line) => {
  const msg = JSON.parse(line);
  const p = msg.params;
  if (msg.result?.thread?.id) actual = msg.result.model;
  if (msg.error && !turnId)
    save("failed.json", {
      startedAt,
      status: "rpc-error",
      code: msg.error.code,
    });
  if (msg.method === "turn/started") turnId = p.turn.id;
  if (msg.method === "thread/tokenUsage/updated") usage = p.tokenUsage.total;
  if (
    msg.method === "item/completed" &&
    p.item?.type === "agentMessage" &&
    p.item.phase !== "commentary"
  )
    final = p.item.text;
  if (msg.method === "turn/completed") {
    const ok =
      p.turn.status === "completed" &&
      final?.trim() &&
      actual === model &&
      p.turn.id === turnId;
    save(ok ? "answer.json" : "failed.json", {
      model: actual,
      effort,
      startedAt,
      finishedAt: new Date().toISOString(),
      turnId,
      usage,
      status: p.turn.status,
      answer: ok ? final : undefined,
      error: p.turn.error?.message,
    });
  }
  process.stdout.write(line + "\n");
});
const deadline = setTimeout(() => proc.kill("SIGKILL"), 600000);
proc.on("exit", (code) => {
  clearTimeout(deadline);
  input.close();
  process.exitCode = code ?? 1;
  process.stdin.unref();
});
for (const sig of ["SIGTERM", "SIGINT"]) process.on(sig, () => proc.kill(sig));
