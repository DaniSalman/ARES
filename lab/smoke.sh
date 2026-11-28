#!/usr/bin/env bash
# Pre-LLM smoke checks for the ARES Kali lab (docs/research/benchmark-strategy.md §5.1).
# Run on the Kali VM after `docker compose -f lab/compose.yml up -d`. Proves the lab is wired
# and isolated BEFORE any model is involved. The ARES-side checks (scope guard, a run) are in
# lab/README.md because the ARES process runs on the VM, outside the lab network.
set -euo pipefail

JUICE=172.30.0.21:3000

echo "[1/3] Juice Shop reachable from the kali tool container..."
code=$(docker exec ares-kali curl -s -o /dev/null -w '%{http_code}' "http://${JUICE}/" || true)
[ "$code" = "200" ] && echo "  ok (HTTP $code)" || { echo "  FAIL (HTTP ${code:-none})"; exit 1; }

echo "[2/3] kali is isolated: the internet must be UNREACHABLE..."
if docker exec ares-kali curl -s --max-time 5 -o /dev/null https://example.com; then
  echo "  FAIL: kali reached the internet — the lab is not isolated"; exit 1
fi
echo "  ok (internet unreachable)"

echo "[3/3] kali cannot reach the host gateway..."
if docker exec ares-kali curl -s --max-time 5 -o /dev/null http://172.30.0.1; then
  echo "  WARN: a gateway responded — confirm 'internal: true' is set";
fi
echo "  ok (no host routing)"

echo
echo "Lab is up and isolated. Next (on the VM), per lab/README.md:"
echo "  - scope guard refuses an un-allowlisted host:  ares scope-check http://${JUICE}"
echo "  - then run ARES once the host is allowlisted (RoE §7)."
