set -euo pipefail
failures=0
while sleep 60; do
    if curl -fsS --max-time 5 http://127.0.0.1:4080/api/v1/state >/dev/null &&
       curl -fsS --max-time 5 http://127.0.0.1:4110/health >/dev/null &&
       test -f "$HOME/heartbeat" &&
       test "$(( $(date +%s) - $(stat -c %Y "$HOME/heartbeat") ))" -lt 240; then
        failures=0
    else
        failures=$((failures+1))
        echo "Local service health check failed: $failures" >&2
        if ((failures >= 3)); then exit 1; fi
    fi
done
