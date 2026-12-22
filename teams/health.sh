set -euo pipefail
curl -fsS http://127.0.0.1:4080/api/v1/state >/dev/null
curl -fsS http://127.0.0.1:4110/health >/dev/null
icode-teams business account status --json | node -e 'const v=JSON.parse(require("fs").readFileSync(0)); if(v.status!=="ok"||v.value.account?.username!==process.env.ACCOUNT) process.exit(1)'
