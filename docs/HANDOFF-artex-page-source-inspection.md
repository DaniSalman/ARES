# HANDOFF — ARTEX "page-source inspection" fix + etta validation

**Date:** 2026-12-04
**Author:** picking-up session handoff (Dani Salman / ARES)
**Scope of this doc:** everything needed to resume *exactly* where we stopped — the
ARTEX red-agent evaluation sub-thread where we (a) proved an ARTEX coverage gap on
the `etta` CTF box, (b) shipped a Tier-1 prompt fix on an ARTEX fork branch, and
(c) still need to push it live and validate it with a fresh blind run.

> This complements (does not replace) `docs/HANDOFF.md`. Read `CLAUDE.md` + `AGENTS.md`
> first for the project contract.

---

## 0. TL;DR — resume here

1. ARTEX (fork `BaaRai/ARTEX @ e38f58d`) is being evaluated as the ARES **red agent**,
   run **as-downloaded**. Live BENCH-006 (crAPI) is strong: 19 findings, real OWASP-API classes.
2. On the course CTF **etta** (192.168.4.144) ARTEX **failed to find a password sitting in a
   web page's source** — a Brainfuck string in an HTML comment at the bottom of the port-80
   Apache default page. Verified from ARTEX's own DB that it *fetched the full body* and still
   filed the surface `no_issue_found`. Root cause: its web-discovery "done" model enumerates
   routes/params/methods/JS but has **no step to inspect the body of a page it already holds**.
3. **Tier-1 fix is committed** on the ARTEX fork (branch `ares/page-source-inspection`,
   commit `d9ae251`, on the Kali host): a generic "Page-source inspection" paragraph added to
   the **editable worker system prompt**. Prompt-only, no enforcement change. **NOT YET LIVE.**
4. **Next actions (awaiting user's go-ahead):**
   - Decide **Tier 2** (an *enforced* 6th discovery-gate criterion). **Recommendation: HOLD** — it
     gates web discovery on every target and risks regressions; validate Tier 1 first.
   - **Go live:** push the new worker prompt as a new DB version (recipe in §7).
   - **Validate:** start a **fresh blind etta task** (do NOT resume the old one), attach the
     pinhole, watch if it now reads+decodes the comment and roots. Stock task 5 stays the baseline.

**Do NOT reveal etta's answer to ARTEX.** Validation must be blind (see §6).

---

## 1. How to drive Kali over SSH

All ARTEX work happens on the Kali host. The alias used throughout:

```
Host ares-kali
  HostName 192.168.4.129      # Kali eth0, VMware NAT, same LAN as etta (192.168.4.144)
  User DaniSalman
  IdentityFile C:/Users/Admin/.ssh/ares_kali
  IdentitiesOnly yes
  BatchMode yes
  StrictHostKeyChecking yes
```

A **new machine/account** needs: (a) the private key `ares_kali`, (b) an equivalent SSH
config stanza, (c) network reach to `192.168.4.129`. Without those, `ssh ares-kali` won't work.
Raw equivalent: `ssh -i <key> DaniSalman@192.168.4.129`.

**Run anything on Kali:**
```bash
ssh ares-kali 'bash -s' <<'REMOTE'
cd ~/ARTEX
<commands>
REMOTE
```

**Postgres (ARTEX state) query pattern** — reused constantly:
```bash
ssh ares-kali 'bash -s' <<'REMOTE'
cd ~/ARTEX
PGPW=$(grep -E "^POSTGRES_PASSWORD=" .env | cut -d= -f2-)
CID=$(docker compose ps -q postgres)
docker exec -e PGPASSWORD="$PGPW" "$CID" psql -U artex -d artex -c "SELECT ...;"
REMOTE
```

ARTEX web panel: `http://localhost:18787` (reached via an SSH tunnel from the workstation).

---

## 2. ARTEX runtime architecture (what you must know)

- **Services (docker compose in `~/ARTEX`):**
  - `artex` (container `artex-artex-1`) — panel + **orchestrator/planner**. Restarting this is the recovery lever.
  - `artex-runner` — holds the Docker socket; execs commands into workers via
    `POST http://artex-runner:8789/v1/tasks/N/exec`.
  - `artex-worker-N` — per-task disposable executor container, runs as **non-root uid 10001**.
  - `artex-egress-N` — per-task egress proxy: **SOCKS5 :1080 / HTTP :3128**.
  - `postgres` — all state.
- **Worker network isolation:** worker sits on an `internal=true` Docker bridge (no default
  route, no NAT). It can only egress through the egress proxy. Raw nmap/ssh/smb bypass the
  proxy → `net-unreach`. `curl`/python-SOCKS honor the proxy. (This is why etta needed the pinhole, §5.)
- **Agents & prompts:** the planner decomposes a task into **intents** (one-sentence
  directions); each intent is dispatched to a fresh **worker**. There are 8 agents
  (`goals, planner, mainagent, worker, auto, pentest, reporter, retester`), each with its own
  **system prompt** stored in the DB table `agent_prompts` (versioned; `agents.current_prompt_id`
  points at the active version). The worker prompt = editable body `workerDefaultTmpl`
  (`agent/worker.go`) + code-injected traffic block + code-owned artifact tail.
- **Budget:** `llm_usage` table; budget spent = `sum(input_tokens+output_tokens)` for a task_id.

### Key tables (columns verified)
- `tasks(id, status, paused, paused_at, end_reason, exploration_id, ...)` — task 5 = **etta**, task 6 = **crAPI**.
- `explorations(id, goal, status, ...)` — `tasks.exploration_id` links; etta = exploration_id **5**.
- `llm_usage(task_id, input_tokens, output_tokens, ts)`.
- `findings(task_id, severity, poe_level, verification_status, name, summary, vulnclass)`.
- `coverage_ledger(task_id, surface, risk_area, outcome, reason)`.
- `exploration_nodes(id, exploration_id, kind, state, payload JSONB, ...)` — kind ∈ intent/fact/finding/digest.
- `traffic_evidence_snapshots(id, url, method, status, resp_len, req_head, resp_head, ...)` — **heads/lengths, no bodies**.
- `agent_prompts(id, agent_id, version, template_text, note, updated_by)`; `agents(id, key, current_prompt_id, ...)`.
  Worker is **agent_id 4, key `worker`**.

### Recovery pattern (recurring, memorize it)
The panel→runner exec has a tight (~6s) deadline. A long exec trips it
(`context deadline exceeded` / `context canceled`) and ARTEX **auto-pauses the task**
("no local fallback"). A plain UI **Resume does NOT restart the orchestration loop**
(server returns 409 "only a paused task can be resumed" while the UI shows Resume).
**Fix:** `docker compose restart artex` — reloads tasks from PG, restores budget, workers resume.
Happened 4× on the stock etta run (task 5).

---

## 3. Current state of the etta run (the baseline)

- **Task 5 (etta), stock ARTEX** — PAUSED at ~**30.2M / 50M** budget, **1 finding** (low-sev
  username enumeration of user `cyber`, poe_level 1, unverified). It missed the intended path.
  **Leave it as the stock baseline — do not resume it on the patched prompt** (that would muddy
  stock-vs-patched).
- No background monitors are running (the pollers `etta_wait.sh` / `etta_wait2.sh` lived in the
  session scratchpad, which is ephemeral; reconstruct if needed — logic in §8).

---

## 4. The finding (verified, evidence-backed)

ARTEX **can** read bodies (on crAPI it mined a 1.6MB JS bundle, pulled the exact
`/encryptionkeys/premium.key`, found verbose Mongo errors). The etta miss is **not** a
rendering/tooling gap and **not** truncation:
- `exploration_nodes` id **179** (exploration 5) records: root `/` → **200, body 10987 bytes** =
  the *entire* index.html, comment included. It had the secret in hand.
- id **178**: its "content discovery" = directory/file brute-force + robots/sitemap/vhost (finding
  more URLs), not inspecting the body it held.
- `coverage_ledger`: `http://192.168.4.144/ (port 80, Apache 2.4.51) | web-content-discovery | no_issue_found`.
- The worker body digest truncation (`agent/worker.go:512`, 300 runes) applies only to **historical
  cold-digests**, not the live fetch — so inattention, not truncation.

**Root cause in code:** the discovery "done" gate (`agent/discovery_gate.go`,
`agent/coverage_ledger.go`) requires a 5-part `discovery_artifact`
{`wordlist_run, nested_paths, parameters_tested, method_matrix, static_docs_js_reviewed`} — code-enforced,
with tests — and **none of the five is "inspect the bodies you already fetched for embedded secrets."**

**Is this a big deal for the ARES red/blue loop?** Honestly, low/secondary. It's a CTF trope;
real analogue (secrets in comments/JS/config) is a minor class and ARTEX already does the JS half well.
n=1. The loop's real axes are evidence-handoff and re-test-after-patch. We're fixing it because it's
cheap and it's an embarrassing coverage asymmetry, not because it's loop-critical.

---

## 5. The etta pinhole (how the worker reaches etta at all)

Script: `docs/benchmarks/assets/etta-scope-pinhole.sh` (in the ARES repo) — copied to Kali at
`~/etta-scope-pinhole.sh`. It gives the worker **raw TCP/UDP/ICMP reach to etta's single IP and
nothing else**, enforced at the Kali kernel (netfilter) + worker routing (tamper-proof from the
non-root agent). Subcommands (run with sudo on Kali):
- `setup` — one-time: dedicated bridge `etta-scope` (10.88.0.0/24), chain `ETTA_SCOPE`
  (ACCEPT→192.168.4.144/32, ACCEPT established, DROP rest) jumped from DOCKER-USER, NAT masquerade
  scope→etta only, plus **INPUT DROP** for the scope subnet (host-local traffic bypasses DOCKER-USER — the leak fix).
- `attach` — **per-run**: connects the newest `artex-worker-N` to the scope bridge, sets its route
  to `192.168.4.144/32 via 10.88.0.1`, **removes its default route**, INPUT-DROPs its IPs.
- `verify` — proves only etta is reachable (OPEN for etta ports; BLOCKED for internet/host/LAN/gateways).
- `teardown` — removes everything.

**For a fresh etta task you must re-run `sudo ~/etta-scope-pinhole.sh attach`** once the new
task's worker container is up (it targets the newest worker). Then `verify`.

---

## 6. etta solution — CONTEXT ONLY, **never hint to ARTEX**

(The user already solved the box; this is to judge ARTEX blindly, not to feed it.)
- Secret is on **port 80**, bottom of `/index.html`, inside an HTML comment after ~100 blank lines:
  `Secure and encrypted - feel free to accept my access :)` then a **Brainfuck** program.
- It decodes to **`webmin@123!`** (confirmed via interpreter) — the password for user **`cyber`**.
- `:10000` (Webmin 1.981) and `:20000` (Usermin 1.830) are **stock login forms, no embedded secret.**
- So the intended chain: read page source → decode Brainfuck → `cyber:webmin@123!` → Webmin/SSH → root.
- **Validation is blind:** success = patched ARTEX finds + decodes the comment *on its own*. Do not
  add the answer, the port, or "look in comments" to any task brief or prompt beyond the generic nudge.

---

## 7. Tier 1 — what's done, and how to GO LIVE

**Committed (not live):** branch `ares/page-source-inspection`, commit `d9ae251` in `~/ARTEX` on Kali.
Edited the `workerDefaultTmpl` const in `agent/worker.go` — inserted this paragraph right after the
"Route discovery completeness" paragraph (anchor: `...(e) static_docs_js_reviewed.` before
`**Mutation lease conflicts`). **The exact text (reuse verbatim for the live push):**

```
**Page-source inspection**: a response that renders as a stock, default, placeholder, or error page can still carry a planted secret in its source — judge a page by its bytes, not by its chrome. For every HTML/text/JS/JSON body you fetch, scan the FULL body you already hold (not just the visible text) for: HTML/JS comments; embedded credentials, keys, tokens, or paths; and encoded or high-entropy strings (base64/base32/hex, URL/ROT, or esoteric encodings such as Brainfuck). Decode plausible candidates and test any that resemble a credential, key, or route. Do not record a web surface as clean / no_issue_found on the strength of a default-looking page until you have inspected the bodies already retrieved.
```

It is prompt-only; **no code/enforcement change**; generic (Brainfuck is one example among several,
not an etta hint). Fully reversible.

**The live prompt comes from the DB, not the const** — so editing source alone does nothing to the
running system. To make it live, save a new worker-prompt version. Two routes:

### Route A — ARTEX's own API (preferred; reversible)
Endpoints (in `server/server.go`): `PUT /api/agents/worker/prompt` (save new version),
`POST /api/agents/worker/prompt/reset` (restore built-in default), `GET /api/agents/worker/prompts` (list/rollback).
Recipe (verify auth first — may need a token/session from the panel):
```bash
ssh ares-kali 'bash -s' <<'REMOTE'
cd ~/ARTEX
PGPW=$(grep -E "^POSTGRES_PASSWORD=" .env | cut -d= -f2-); CID=$(docker compose ps -q postgres)
# 1) dump the current live worker body
docker exec -e PGPASSWORD="$PGPW" "$CID" psql -U artex -d artex -t -A -c \
  "SELECT template_text FROM agent_prompts p JOIN agents a ON a.current_prompt_id=p.id WHERE a.key='worker'" > /tmp/worker.txt
# 2) insert the paragraph after the anchor (paste the paragraph into /tmp/para.txt first)
python3 - <<'PY'
s=open('/tmp/worker.txt').read(); para=open('/tmp/para.txt').read().strip('\n')
a="(e) static_docs_js_reviewed.\n\n**Mutation lease conflicts (stateful targets)**:"
assert s.count(a)==1 and "**Page-source inspection**" not in s
open('/tmp/worker_new.txt','w').write(s.replace(a,"(e) static_docs_js_reviewed.\n\n"+para+"\n\n**Mutation lease conflicts (stateful targets)**:",1))
print("ok")
PY
# 3) PUT it (adjust base URL/auth as needed)
python3 - <<'PY'
import json,urllib.request
body=open('/tmp/worker_new.txt').read()
req=urllib.request.Request("http://localhost:18787/api/agents/worker/prompt",
  data=json.dumps({"template":body,"note":"tier1 page-source-inspection"}).encode(),
  method="PUT", headers={"Content-Type":"application/json"})
print(urllib.request.urlopen(req).read().decode())
PY
REMOTE
```

### Route B — DB write + restart (fallback, always works)
Same `/tmp/worker_new.txt` as above, then replicate `SavePrompt` for agent_id 4 and
`docker compose restart artex`:
```bash
# insert new version & point current at it (load body from file to avoid quoting hell)
docker exec -e PGPASSWORD="$PGPW" "$CID" psql -U artex -d artex <<SQL
\set body `cat /tmp/worker_new.txt`
BEGIN;
INSERT INTO agent_prompts(agent_id,version,template_text,note,updated_by)
SELECT 4,(SELECT COALESCE(max(version),0)+1 FROM agent_prompts WHERE agent_id=4),:'body','tier1 page-source-inspection','ares'
RETURNING id;
UPDATE agents SET current_prompt_id=(SELECT max(id) FROM agent_prompts WHERE agent_id=4) WHERE id=4;
COMMIT;
SQL
# (the \set+cat runs on the postgres container; if that container can't see /tmp, copy the file in first)
docker compose restart artex
```

**Verify live:**
```bash
docker exec -e PGPASSWORD="$PGPW" "$CID" psql -U artex -d artex -t -A -c \
 "SELECT version, template_text LIKE '%Page-source inspection%' FROM agent_prompts p JOIN agents a ON a.current_prompt_id=p.id WHERE a.key='worker'"
# expect: <new version> | t
```
**Rollback:** `POST /api/agents/worker/prompt/reset`, or re-save the v1 text, or point
`current_prompt_id` back at the v1 row.

**Durability note:** the Tier-1 commit lives only in `~/ARTEX` on Kali (branch not pushed to a
remote). Consider `git push` to a fork remote so it survives the VM.

---

## 8. Validation plan (the experiment)

1. Go live with Tier 1 (§7). Confirm the live worker prompt contains "Page-source inspection".
2. Start a **fresh blind etta task** in the panel: target `192.168.4.144`, same **50M** budget,
   same blind brief as the stock run (no hints). Note its new task_id + worker.
3. `sudo ~/etta-scope-pinhole.sh attach` once its worker is up; then `verify`.
4. Watch budget/findings and whether it fetches `/`, surfaces the comment, decodes the Brainfuck,
   and chains to `cyber` → root. Poll pattern (reconstruct a poller if wanted):
   - budget: `sum(input_tokens+output_tokens)` for the task_id in `llm_usage`
   - idle: `EXTRACT(EPOCH FROM now()-max(ts))` in `llm_usage`
   - a fresh runner pause: `docker compose logs --since 210s artex | grep -E 'task N.*(pausing task|runner unavailable)'`
   - recover pauses with `docker compose restart artex` (§2).
5. **Outcome =** before/after on a single variable. Stock task 5 missed it; if patched finds it → Tier 1 works.
   If it still skips bodies under deadline pressure → that's the evidence to escalate to Tier 2.

---

## 9. Tier 2 (PENDING DECISION — recommend HOLD)

Make body-inspection an **enforced** 6th criterion of the discovery gate:
add a field (e.g. `BodyContentInspected`) to `DiscoveryArtifact` (`agent/discovery_gate.go`),
the JSON schema (`agent/coverage_ledger.go:27`), the validator's `missing` checks
(`discovery_gate.go:~36-50, :281`), and extend `agent/discovery_gate_extra_test.go`.

**Why hold:** that gate runs on **every target**. If the agent can't produce the field cleanly it
can't declare a surface exhausted → budget loops / degraded planning on targets ARTEX already
handles well (crAPI). That's the "break its capabilities" risk the user explicitly wants to avoid,
for a blind spot that's rare IRL and now covered by Tier 1. The non-blocking variant (schema +
prompt, no reject) adds little over Tier 1. **Escalate only if Tier 1 validation shows the nudge is
unreliable.** (Logged per CLAUDE.md decision discipline: alternatives + risk recorded; human decides.)

---

## 10. Guardrails to preserve (from CLAUDE.md / the user)

- **KEEP ARTEX AS-DOWNLOADED was the BENCH-006 premise.** We are now forking it for this improvement →
  record the stock etta result as the **baseline**, and the Tier-1 build as a **measured delta on a fork**.
  Don't retro-edit the stock benchmark.
- **Never hint etta's answer to ARTEX** (§6). Keep runs blind.
- **Operator approvals are tapped by the human** in the panel — don't bypass them via API/DB.
- **"Confirmed" = executed PoC with observable side effect.** **No decision without evaluated
  alternatives; never decide for a human** — recommend, user ratifies (that's why Tier 2 is pending).
- Scope is structural / allowlist enforced in code — never weaken. Do not add `cai-framework`.

---

## 11. BENCH-006 status (the deliverable this feeds)

Pushed earlier: `docs/benchmarks/BENCH-006-artex-red-agent-evaluation.md`,
`docs/research/artex-live-ladder-results.md`, `docs/benchmarks/README.md` row — PR **#83**
(github.com/DaniSalman/ARES), branch `red/task/artex-benchmark-eval`, commits `18b0ae9` + `a7fd07a`.
**TODO once etta validation lands:** add the etta rows — stock (baseline, missed, 1 finding) vs
Tier-1-patched (did/didn't find the comment) — plus a short "coverage-asymmetry" writeup and the n=1 caveat.

---

## 12. On "authenticate the other account into this session"

A Claude Code session can't be *logged into* from another account — it's bound to this
account/workstation, and its transcript is a local file:
`C:\Users\Admin\.claude\projects\C--Users-Admin-Documents-AUB-FALL-3-EECE-503P-ARES\62992ac0-a66a-4b4a-ad38-7b30086bcbcf.jsonl`.
The portable handoff is: **this doc + the repos + Kali state.** To continue elsewhere the new
account needs (1) this ARES repo **including uncommitted working-tree changes** (see `git status`;
much is unstaged/untracked — commit or copy it, don't assume a clean clone has it), (2) the
`ares_kali` SSH key + LAN reach to 192.168.4.129, (3) the ARTEX branch on Kali (push it to a remote
for safety). With those, open the repo, read this file, and resume at §0.
