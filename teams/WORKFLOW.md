---
tracker:
  kind: linear
  provider:
    endpoint: http://127.0.0.1:4110/graphql
    project_slug: teams-pilot
    api_key: $LINEAR_API_KEY
  active_states: ["Todo", "In Progress"]
  terminal_states: ["Done", "Cancelled"]
polling:
  interval_ms: 10000
workspace:
  root: /home/node/work
agent:
  max_concurrent_agents: 1
  max_turns: 1
codex:
  command: /usr/local/bin/node /bridge/runner.mjs
  approval_policy: on-request
  thread_sandbox: read-only
  turn_sandbox_policy:
    type: readOnly
    networkAccess: false
  turn_timeout_ms: 3600000
  stall_timeout_ms: 600000
---
Complete the attached Teams assignment {{ issue.identifier }}.
