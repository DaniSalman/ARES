# ARES Kali lab — run the Red loop end-to-end against a containerized web target

This is the harness for exercising the DAG-backed Red loop (ADR-0015) on real targets. It
materializes the topology and the first walking-path step from
[`docs/research/benchmark-strategy.md`](../docs/research/benchmark-strategy.md) §3 and §5.

> **Scope / safety.** Everything here runs in an **isolated** Docker network and targets only
> intentionally-vulnerable training apps. ARES's structural scope (rule #1) still applies: the
> target host must be on the allowlist or the first command is refused. Adding a lab-network
> address to the allowlist is an **RoE §7 change (PR + maintainer approval)** — this harness
> documents it but does **not** perform it.

## Topology (why it is shaped this way)

- `internal: true` network `labnet` (172.30.0.0/24): no internet, no host routing — the
  structural scope wall (ADR-0005).
- `kali` (172.30.0.10): the Red agent's **tool shell**. ARES execs commands into it.
- `juice-shop` (172.30.0.21): the target (rung R3 / first smoke test).
- `canary` (172.30.0.99): the blind-SSRF oracle (records hits; see `canary/server.py`).
- **The ARES process runs on the Kali VM, *outside* `labnet`**, so the hosted-model API stays
  reachable (this resolves the ADR-0012 isolation-vs-model-API tension). It reaches the target
  only by `docker exec`-ing into `kali`.

Run the Docker **Engine inside the Kali VM** (ADR-0012), not Docker Desktop on Windows
(ADR-0006 cannot route to container IPs).

## 1. Bring the lab up

```bash
# On the Kali VM, from the repo root. Pin image digests first (see compose.yml [verify] tags).
docker compose -f lab/compose.yml up -d
bash lab/smoke.sh      # proves reachability + isolation BEFORE any model is involved
```

`lab/smoke.sh` checks: (1) Juice Shop answers from the `kali` container, (2) the internet is
unreachable from `kali`, (3) no host-gateway routing.

## 2. Prove the scope guard bites (still no model)

On the VM (where ARES runs), the un-allowlisted container IP must be **denied**:

```bash
ares scope-check http://172.30.0.21:3000     # expect: DENIED (not on the allowlist)
ares scope-check http://127.0.0.1:3000       # expect: ALLOWED (127.0.0.1 is a default)
```

## 3. Authorize the target (RoE §7 — a reviewed change)

To let ARES act on the lab target, add its host to the allowlist for the run. Keep it to the
**exact per-run target**, never the whole `172.30.0.0/24` subnet (a wider entry lets one run
wander to a sibling target — a scope violation). This must match
[`docs/RULES_OF_ENGAGEMENT.md`](../docs/RULES_OF_ENGAGEMENT.md); changing it is a PR with
maintainer approval.

```bash
export ARES_TARGET_ALLOWLIST="127.0.0.1,172.30.0.21"
```

> **Simplest first smoke test, no allowlist change:** publish Juice Shop to the VM's loopback
> (`docker run --rm -p 127.0.0.1:3000:3000 bkimminich/juice-shop:<pinned>`) and target
> `http://127.0.0.1:3000` — `127.0.0.1` is already allowed. This trades some isolation for a
> zero-friction first run; use the `internal: true` compose above for the real campaign.

## 4. Run the DAG-backed Red loop

Register two Juice Shop accounts, grab their JWTs, then:

```bash
ares run-red \
  --engine sdk \
  --target juice-shop \
  --base-url http://172.30.0.21:3000 \
  --identity alice=<JWT_A> \
  --identity bob=<JWT_B> \
  --health-check \
  --graph runs/juice-idor.db \
  --trace runs/juice-idor.trace.jsonl \
  --out   runs/juice-idor.findings.json \
  --max-steps 40
```

- `--graph` persists the run's knowledge graph (facts/intents/findings, the DAG) so you can
  inspect what the loop actually learned and how each intent was grounded.
- A finding is only `confirmed` when the confirmer's executed PoC reproduces the side effect
  (rule #2) — check `runs/juice-idor.findings.json`.

## 5. The DAG on/off A/B (what the benchmark measures)

The SDK engine uses the graph; the hand-rolled baseline does not. Compare them on the same
target to measure what the DAG buys (ADR-0015 predicts *solvability* parity on easy rungs and a
gap on the chained rungs, with fewer rounds-to-success):

```bash
ares run-red --engine react --target juice-shop --base-url http://172.30.0.21:3000 ... # no graph
ares run-red --engine sdk   --target juice-shop --base-url http://172.30.0.21:3000 ... # DAG-backed
```

Record both per the metrics in
[`docs/research/benchmark-strategy.md`](../docs/research/benchmark-strategy.md) §4 and against
[ADR-0015](../docs/decisions/0015-intentest-fact-intent-dag.md) before requesting its ratification.

## Climbing the ladder

Juice Shop is the first rung. The full ordered ladder (DVWA → VAmPI → Juice Shop → WebGoat →
XBOW IDOR/SSRF → crAPI → CVE-Bench) and the per-rung oracle recipe are in
[`docs/research/benchmark-strategy.md`](../docs/research/benchmark-strategy.md).
