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
const first = path.join(dir, "first-start");
if (!fs.existsSync(first)) save("first-start", startedAt);
const remaining = 3600000 - (Date.now() - fs.statSync(first).mtimeMs);
if (remaining <= 0) throw Error("Job expired");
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
    req.params.dynamicTools = [
      {
        type: "function",
        name: "search_source",
        description:
          "在只读 Teams 仓库中搜索一个路径片段、符号或文字，返回路径和匹配行。",
        inputSchema: {
          type: "object",
          properties: { query: { type: "string" } },
          required: ["query"],
          additionalProperties: false,
        },
      },
      {
        type: "function",
        name: "read_source",
        description: "读取 Teams 源码相对路径从指定行开始的 100 行。",
        inputSchema: {
          type: "object",
          properties: { path: { type: "string" }, start: { type: "integer" } },
          required: ["path", "start"],
          additionalProperties: false,
        },
      },
    ];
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
      snapshot.scopeText,
      snapshot.criteria,
      snapshot.evidence,
    ].join("\n\n");
  }
  proc.stdin.write(JSON.stringify(req) + "\n");
});
input.on("close", () => proc.stdin.end());
let final, usage, actual, turnId;
let calls = 0,
  reads = 0;

const out = createInterface({ input: proc.stdout });
out.on("line", (line) => {
  const msg = JSON.parse(line);
  const p = msg.params;
  if (msg.method === "item/tool/call") {
    let text,
      success = false;
    try {
      if (++calls > 40) throw Error("tool limit");
      text = execFileSync("/usr/bin/python3", ["/bridge/repo.py"], {
        input: JSON.stringify({ tool: p.tool, arguments: p.arguments }),
        encoding: "utf8",
        timeout: 15000,
        stdio: ["pipe", "pipe", "pipe"],
      });
      success = true;
      if (text.trim()) reads++;
    } catch {
      text = "读取失败，检查路径、行号和工具调用次数。";
    }
    proc.stdin.write(
      JSON.stringify({
        id: msg.id,
        result: { success, contentItems: [{ type: "inputText", text }] },
      }) + "\n",
    );
    return;
  }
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
    if (
      /unauthorized|authentication failed|refresh.token|not logged in|invalid.auth|\b401\b/i.test(
        p.turn.error?.message ?? "",
      )
    )
      fs.writeFileSync(path.join(process.env.HOME, "auth-blocked"), startedAt, {
        mode: 0o600,
      });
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
      reads,
      calls,
      status: p.turn.status,
      answer: ok ? final : undefined,
      error: p.turn.error?.message,
    });
  }
  process.stdout.write(line + "\n");
});
const deadline = setTimeout(() => proc.kill("SIGKILL"), remaining);
proc.on("exit", (code) => {
  clearTimeout(deadline);
  if (
    !fs.existsSync(path.join(dir, "answer.json")) &&
    !fs.existsSync(path.join(dir, "failed.json"))
  )
    save("failed.json", { startedAt, status: "interrupted" });
  input.close();
  process.exitCode = code ?? 1;
  process.stdin.unref();
});
for (const sig of ["SIGTERM", "SIGINT"]) process.on(sig, () => proc.kill(sig));
