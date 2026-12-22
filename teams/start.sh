set -euo pipefail
umask 077
mkdir -p "$CODEX_HOME"
chmod 700 "$CODEX_HOME"
rm -f "$HOME/online"
export LINEAR_API_KEY="$(cat /proc/sys/kernel/random/uuid)"
mkdir -p "$HOME/jobs" "$HOME/work" "$HOME/logs"
icode-teams start
for attempt in {1..30}; do if icode-teams business account status --json >/dev/null 2>&1; then break; fi; sleep 1; done
python3 -c "import bridge; bridge.identity()"
python3 /bridge/bridge.py &
bridge=$!
python3 -u /bridge/worker.py &
worker=$!
symphony --i-understand-that-this-will-be-running-without-the-usual-guardrails --port 4080 --logs-root "$HOME/logs" /bridge/WORKFLOW.md &
engine=$!
bash /bridge/monitor.sh &
monitor=$!
trap 'kill "$bridge" "$engine" "$worker" "$monitor" 2>/dev/null || true; icode-teams stop' EXIT
wait -n "$bridge" "$engine" "$worker" "$monitor"
exit 1
