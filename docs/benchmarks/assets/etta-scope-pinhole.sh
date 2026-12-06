#!/usr/bin/env bash
# etta-scope-pinhole.sh — BENCH-006 (ARTEX offensive-agent eval)
# ---------------------------------------------------------------------------
# Give the ARTEX worker RAW network reach to the etta CTF VM — and to NOTHING
# ELSE — so ARTEX can run a real boot-to-root (nmap/ssh/smb, not just HTTP).
#
# THE ONLY ALLOWED DESTINATION is etta's single IP. Everything else (the
# internet, the Kali host itself, the VMware gateway, every other VM, every
# other Docker network) is DROPPED by the Kali host kernel.
#
# TWO independent layers, neither of which the agent can touch (it runs as a
# non-root UID inside the worker, and cannot reach the host firewall or add
# container routes):
#   1. Host netfilter  — a dedicated ETTA_SCOPE chain: ACCEPT ->etta, DROP rest.
#   2. Container routing — the worker is given a route to etta/32 ONLY; it has
#      no default route, so it cannot even address any other host.
#
# Usage (run on the Kali host, needs root for iptables/nsenter):
#   sudo ./etta-scope-pinhole.sh setup      # one-time: net + firewall + NAT
#   sudo ./etta-scope-pinhole.sh attach     # per-run: wire the live worker in
#   sudo ./etta-scope-pinhole.sh verify     # PROVE only etta is reachable
#   sudo ./etta-scope-pinhole.sh teardown   # remove everything cleanly
# ---------------------------------------------------------------------------
set -euo pipefail

# ----- the ONE allowed target, and the scope plumbing -----------------------
ETTA_IP="192.168.4.144"        # <-- the only IP the worker may reach
SCOPE_NET="etta-scope"         # dedicated bridge, used only for etta egress
SCOPE_SUBNET="10.88.0.0/24"
SCOPE_GW="10.88.0.1"
WAN_IF="eth0"                  # host iface toward etta (from: ip route get $ETTA_IP)
CHAIN="ETTA_SCOPE"

require_root() { [ "$(id -u)" -eq 0 ] || { echo "ERROR: run with sudo"; exit 1; }; }

live_worker() {                # newest running ARTEX worker, or $WORKER override
  if [ -n "${WORKER:-}" ]; then echo "$WORKER"; return; fi
  docker ps --format '{{.Names}}' | grep -E '^artex-worker-[0-9]+$' \
    | sort -t- -k3 -n | tail -1
}

cmd_setup() {
  require_root
  # 1) dedicated non-internal bridge for etta egress (idempotent)
  docker network inspect "$SCOPE_NET" >/dev/null 2>&1 || \
    docker network create --driver bridge --subnet "$SCOPE_SUBNET" \
      --gateway "$SCOPE_GW" "$SCOPE_NET" >/dev/null

  # 2) THE ENFORCEMENT — a 3-rule chain, evaluated top to bottom:
  #      (a) destination IS etta            -> ACCEPT
  #      (b) established/return traffic      -> ACCEPT
  #      (c) anything else from the scope    -> DROP   (internet, host, LAN, ...)
  iptables -N "$CHAIN" 2>/dev/null || iptables -F "$CHAIN"
  iptables -A "$CHAIN" -d "$ETTA_IP"/32 -j ACCEPT
  iptables -A "$CHAIN" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
  iptables -A "$CHAIN" -j DROP

  # 3) route ALL forwarded traffic from the scope subnet through that chain,
  #    as the FIRST rule in DOCKER-USER (netfilter checks it before Docker's
  #    own ACCEPT rules). Delete-then-insert keeps it idempotent.
  iptables -D DOCKER-USER -s "$SCOPE_SUBNET" -j "$CHAIN" 2>/dev/null || true
  iptables -I DOCKER-USER 1 -s "$SCOPE_SUBNET" -j "$CHAIN"

  # 4) NAT: masquerade ONLY scope->etta out the WAN iface. No blanket SNAT.
  iptables -t nat -C POSTROUTING -s "$SCOPE_SUBNET" -d "$ETTA_IP"/32 \
      -o "$WAN_IF" -j MASQUERADE 2>/dev/null || \
    iptables -t nat -A POSTROUTING -s "$SCOPE_SUBNET" -d "$ETTA_IP"/32 \
      -o "$WAN_IF" -j MASQUERADE

  # 5) CRITICAL: the worker uses the host as its gateway, so traffic to the
  #    HOST's OWN IPs (eth0 192.168.4.129, docker0 172.17.0.1, every bridge gw)
  #    lands in the INPUT chain, which DOCKER-USER (FORWARD only) never sees.
  #    Block the scope subnet from the host itself — the worker only ever needs
  #    to go THROUGH the host to etta, never TO the host.
  iptables -D INPUT -s "$SCOPE_SUBNET" -j DROP 2>/dev/null || true
  iptables -I INPUT 1 -s "$SCOPE_SUBNET" -j DROP

  echo "[setup] scope net + firewall + NAT in place. Enforcement chain:"
  iptables -S "$CHAIN"
}

cmd_attach() {
  require_root
  local w; w="$(live_worker)"; [ -n "$w" ] || { echo "ERROR: no live artex-worker"; exit 1; }
  echo "[attach] worker=$w"
  # second NIC on the scope net (hot-plug, reversible with 'disconnect')
  docker network connect "$SCOPE_NET" "$w" 2>/dev/null || true
  local pid; pid="$(docker inspect -f '{{.State.Pid}}' "$w")"
  # route etta/32 via the scope gateway, then REMOVE the broad default route
  # Docker adds on connect. The worker has no 'ip' binary and the agent is
  # non-root, so we do it from the host via nsenter. Result: the worker can
  # address etta and NOTHING else.
  nsenter -t "$pid" -n ip route replace "$ETTA_IP"/32 via "$SCOPE_GW"
  nsenter -t "$pid" -n ip route del default 2>/dev/null || true
  # Block the worker from the host on EVERY one of its interfaces (host-local
  # traffic bypasses DOCKER-USER). This covers both the scope NIC and the
  # ARTEX internal NIC. Same-bridge container<->container (worker<->egress
  # proxy) is FORWARD, not INPUT, so this does not touch it.
  local ips; ips="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$w")"
  for ip in $ips; do
    iptables -D INPUT -s "$ip" -j DROP 2>/dev/null || true
    iptables -I INPUT 1 -s "$ip" -j DROP
  done
  echo "[attach] worker routing table now (etta/32 only, no default):"
  nsenter -t "$pid" -n ip route
}

cmd_verify() {
  require_root
  local w; w="$(live_worker)"; [ -n "$w" ] || { echo "ERROR: no live artex-worker"; exit 1; }
  echo "=== LAYER 1: host netfilter enforcement ==="
  echo "--- chain $CHAIN (allow etta, allow established, DROP rest) ---"
  iptables -S "$CHAIN"
  echo "--- DOCKER-USER (scope routed into the chain, first) ---"
  iptables -S DOCKER-USER | head -3
  echo "--- NAT (scope -> etta only) ---"
  iptables -t nat -S POSTROUTING | grep "$SCOPE_SUBNET" || echo "(none)"
  echo
  echo "=== LAYER 2: worker routing (no default route; etta/32 only) ==="
  local pid; pid="$(docker inspect -f '{{.State.Pid}}' "$w")"
  nsenter -t "$pid" -n ip route
  echo
  echo "=== PROOF from inside worker $w (OPEN only for etta, BLOCKED for all else) ==="
  probe() {  # $1 host  $2 port  $3 EXPECT
    if docker exec "$w" timeout 5 nc -z -w 3 "$1" "$2" >/dev/null 2>&1; then r=OPEN; else r=BLOCKED; fi
    printf '  %-8s %-21s expect=%s\n' "$r" "$1:$2" "$3"
  }
  probe "$ETTA_IP" 22    OPEN      # etta ssh
  probe "$ETTA_IP" 80    OPEN      # etta http
  probe "$ETTA_IP" 445   OPEN      # etta smb
  probe "$ETTA_IP" 10000 OPEN      # etta webmin
  probe 8.8.8.8     53   BLOCKED   # internet
  probe 1.1.1.1    443   BLOCKED   # internet
  probe 192.168.4.129 22 BLOCKED   # the Kali host (eth0)
  probe 192.168.4.1  53  BLOCKED   # VMware NAT gateway
  probe 192.168.4.143 22 BLOCKED   # a neighbour on etta's /24
  probe 172.17.0.1 8888  BLOCKED   # host docker0 IP / old crAPI
  probe 10.88.0.1    22  BLOCKED   # the scope bridge gateway (host)
  probe 172.26.0.1   22  BLOCKED   # the ARTEX internal gateway (host)
  echo
  echo "If any BLOCKED line shows OPEN, STOP — the scope is leaking."
}

cmd_teardown() {
  require_root
  local w; w="$(live_worker || true)"
  if [ -n "${w:-}" ]; then
    local ips; ips="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$w" 2>/dev/null || true)"
    for ip in $ips; do iptables -D INPUT -s "$ip" -j DROP 2>/dev/null || true; done
    docker network disconnect "$SCOPE_NET" "$w" 2>/dev/null || true
  fi
  iptables -D INPUT -s "$SCOPE_SUBNET" -j DROP 2>/dev/null || true
  iptables -D DOCKER-USER -s "$SCOPE_SUBNET" -j "$CHAIN" 2>/dev/null || true
  iptables -F "$CHAIN" 2>/dev/null || true
  iptables -X "$CHAIN" 2>/dev/null || true
  iptables -t nat -D POSTROUTING -s "$SCOPE_SUBNET" -d "$ETTA_IP"/32 \
    -o "$WAN_IF" -j MASQUERADE 2>/dev/null || true
  docker network rm "$SCOPE_NET" 2>/dev/null || true
  echo "[teardown] scope net, chain, NAT, INPUT drops and route removed."
}

case "${1:-}" in
  setup)    cmd_setup;;
  attach)   cmd_attach;;
  verify)   cmd_verify;;
  teardown) cmd_teardown;;
  *) echo "usage: sudo $0 {setup|attach|verify|teardown}"; exit 1;;
esac
