#!/usr/bin/env bash
# Drive the mock CRM without remembering the URLs.
#
#   ./scripts/simulate.sh burst 25
#   ./scripts/simulate.sh one "My card was stolen on the train"
#   ./scripts/simulate.sh status

set -euo pipefail

CRM_URL="${CRM_URL:-http://localhost:3001}"

usage() {
    cat <<'EOF'
Usage: scripts/simulate.sh <command> [args]

  burst [count] [delay_ms]   Submit a batch of tickets from the built-in corpus
  one "<description>"        Submit a single ticket
  status                     Show simulator counters and fault-injection settings
  health                     Check that the simulator is running

Environment:
  CRM_URL   default http://localhost:3001
EOF
}

case "${1:-}" in
    burst)
        count="${2:-25}"
        delay="${3:-30}"
        curl -fsS -X POST "$CRM_URL/simulate/burst" \
            -H 'content-type: application/json' \
            -d "{\"count\": $count, \"delay_ms\": $delay}" | python3 -m json.tool
        ;;
    one)
        description="${2:-}"
        if [[ -z "$description" ]]; then
            echo "one requires a description" >&2
            usage
            exit 1
        fi
        python3 - "$CRM_URL" "$description" <<'PY'
import json
import sys
import urllib.request

url, description = sys.argv[1], sys.argv[2]
payload = json.dumps({"description": description, "customer_id": "cust-manual"}).encode()
request = urllib.request.Request(
    f"{url}/simulate/submit",
    data=payload,
    headers={"content-type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(request) as response:
    print(json.dumps(json.load(response), indent=2))
PY
        ;;
    status)
        curl -fsS "$CRM_URL/simulate/status" | python3 -m json.tool
        ;;
    health)
        curl -fsS "$CRM_URL/health" | python3 -m json.tool
        ;;
    *)
        usage
        exit 1
        ;;
esac
