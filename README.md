# ARES — Adversarial Self-Hardening for Application Security

> An autonomous, dual-agent AI security system: a **Red Team agent** runs real
> CLI security tools against an *authorized, deliberately-vulnerable* staging
> target to find and **prove** vulnerabilities, paired with a **Blue Team agent**
> that reads the attack trace, patches the weakness, and hands it back for
> re-verification — a continuous **exploit → patch → re-test** loop.

**Course:** EECE 503P / 798S (Agentic Systems), AUB — 40% of the grade.
**Team:** Dani Salman (owner), Ibrahim Khaled, Samer Barakat.
**Instructor:** Ammar Mohanna.

---

## ⚠️ Authorization first

ARES runs **real** security tooling. It may only ever be pointed at targets we
are explicitly authorized to test, listed in
**[`docs/RULES_OF_ENGAGEMENT.md`](docs/RULES_OF_ENGAGEMENT.md)**. Scope is
enforced **structurally** — a host/IP allowlist checked in code at the
tool-calling layer before anything runs. Do not run any part of this system
against a host you do not own or have written permission to test.

## What makes ARES different

- **Tool-orchestrated AI, not a text generator.** The LLM is the reasoning brain
  that *drives verified tools* (nmap, scanners, fuzzers). A vulnerability is only
  **confirmed** when an executed proof-of-concept produces an observable side
  effect — never on an LLM's assertion.
- **Dynamic, not static.** It proves exploitability against a *running* system,
  then patches and re-tests — complementary to static SAST/white-box review.
- **Continuous DevSecOps.** Designed to fit CI/CD, not a once-a-year audit.
- **Inspectable by design.** Open-weight / self-hosted models and full trajectory
  tracing, so *how* the agent reached a conclusion is auditable — which is how
  this course grades agentic systems (trajectory over outcome).

## v1 scope (what we are actually building)

One Red agent + one Blue agent, each a **single internal reasoning loop** (no
multi-agent handoffs in v1), against a deliberately vulnerable practice app
(**OWASP Juice Shop** is the primary target), focused on **one or two exploit
classes (SSRF and/or IDOR)**. Splitting the loop into specialized sub-agents is
an explicit **v2 stretch goal**. See
[`docs/ITERATION_PLAN.md`](docs/ITERATION_PLAN.md).

## The hard problems (our real contributions)

1. **Vuln confirmation vs. hallucination** — require an executed PoC with an
   observable side effect before "confirmed".
2. **Structural scope enforcement** — the agent *cannot* act outside the
   authorized target, by construction.
3. **LLM-as-judge reliability** — force chain-of-thought before any verdict; see
   [`docs/EVALUATION.md`](docs/EVALUATION.md).
4. **Authorization as a first-class artifact** — a living rules-of-engagement doc,
   restated at the top of every agent prompt.

## Repository map

```
ARES/
├── AGENTS.md              # ← the contributor/agent contract: READ FIRST
├── CLAUDE.md              # pointer for Claude Code / AI agents
├── README.md              # you are here
├── docs/                  # architecture, RoE, iteration plan, evaluation, decisions
├── openspec/              # spec-driven-development specs & changes (committed)
├── backlog/               # backlog.yml → seeded into GitHub issues
├── src/ares/              # the system: red / blue / scope / tooling / eval
├── tests/                 # unit + harness tests
└── .github/               # issue/PR templates, labels, CI & automation workflows
```

## Getting started

```bash
git clone https://github.com/DaniSalman/ARES.git && cd ARES
python -m venv .venv && . .venv/Scripts/activate   # bin/activate on macOS/Linux
pip install -e ".[dev]"
cp .env.example .env         # fill in model + target config (never commit .env)
pytest && openspec validate --all
```

Then read **[`AGENTS.md`](AGENTS.md)** and
**[`docs/RULES_OF_ENGAGEMENT.md`](docs/RULES_OF_ENGAGEMENT.md)** before writing
any code.

## Running the Red agent (walking skeleton)

The first end-to-end slice attacks **OWASP Lab 001** (broken access control /
IDOR) on `127.0.0.1:4001`. A real run needs a tool-calling model and its API key:

```bash
export ARES_RED_MODEL=...     # any LiteLLM model id — the backbone is a free choice, not OpenAI-locked
export OPENAI_API_KEY=...     # or whatever key your chosen model uses (e.g. ANTHROPIC_API_KEY)
ares run-red --target lab001               # hand-rolled loop (default engine)
ares run-red --target lab001 --engine sdk  # OpenAI Agents SDK loop (ADR-0014)
#   -> findings.json  (schema-validated; `confirmed` only via a replayed PoC)
#   -> trace.jsonl    (one line per step: thought / action / observation)
```

Run it **inside the isolated Kali VM** (see
[`docs/decisions/0012-red-execution-environment.md`](docs/decisions/0012-red-execution-environment.md)):
the lab binds localhost and the VM is on NAT, so the agent reaches the model API
and the target but any mess is a snapshot away from undo. The in-code scope guard
refuses any out-of-scope target; full no-egress containment is the ADR-0005
container, deferred. The **deterministic** path (no model or key needed) is the
test suite: `pytest -k "cli or integration"`.

**Loop engine (`--engine`):** `react` (default) is the hand-rolled ReAct loop we
own; `sdk` runs the same loop on the **OpenAI Agents SDK**
([`docs/decisions/0014-red-loop-substrate-sdk.md`](docs/decisions/0014-red-loop-substrate-sdk.md)),
driven through our own LiteLLM model seam — so the backbone LLM stays any LiteLLM
model and **no** trajectory or target data is sent to third-party telemetry (SDK
tracing is disabled). Both engines reuse the same scope guard, confirmer and
findings schema; they differ only in loop plumbing.

## Viewing the live graph

Give the SDK run `--graph demo.db`, then open the viewer on the same machine
and point it at that file. You can open the viewer before the file exists.

```bash
ares graph-view --db demo.db
```

Open the loopback address printed by the command, `http://127.0.0.1:8765` by
default. Choose a run, select any asset or exploration record to follow its saved
links, and pause the refresh when walking someone through a sequence.

The asset pane shows references separately from assets with saved test evidence.
The exploration pane shows directed lineage and reported states. Stable IDs let
you follow the same records as the graph grows. The browser receives a limited
display record with typed identifiers and statuses.

## How we work (very short)

- Everything is tracked on **GitHub** (issues + one org Project). No Jira.
- **OpenSpec** before non-trivial code: propose → apply → archive.
- **One task = one PR**, linked with `Closes #N`.
- Full rules: [`AGENTS.md`](AGENTS.md).

## License

MIT — see [`LICENSE`](LICENSE). This is coursework; the offensive capabilities
are for authorized testing of our own and designated practice targets only.
