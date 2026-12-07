# ARES — Adversarial Self-Hardening for Application Security

> An autonomous, dual-agent AI security system: a **Red Team agent** runs real
> CLI security tools against an *authorized, deliberately-vulnerable* staging
> target to find and **prove** vulnerabilities, paired with a **Blue Team agent**
> that reads the attack trace, patches the weakness, and hands it back for
> re-verification — a continuous **exploit → patch → re-test** loop.

**Course:** EECE 503P / 798S (Agentic Systems), AUB — 40% of the grade.
**Team:** Ibrahim Khaled, Dani Salman, Samer Barakat (equal co-owners and co-maintainers).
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

| Working on | Start here |
| --- | --- |
| Running or changing the CLI | [`src/ares/cli.py`](src/ares/cli.py) |
| Agent behavior and tool boundaries | [`src/ares/red/`](src/ares/red/), [`src/ares/blue/`](src/ares/blue/), [`src/ares/scope/`](src/ares/scope/) and [`src/ares/tooling/`](src/ares/tooling/) |
| Evaluation, grading and reporting code | [`src/ares/eval/`](src/ares/eval/) and [`tests/eval/`](tests/eval/) |
| Test coverage and CI | [`tests/`](tests/) and [GitHub workflows](.github/workflows/) |
| Architecture, contributor rules and requirements | [Architecture](docs/ARCHITECTURE.md), [contributor contract](AGENTS.md), [OpenSpec](openspec/) and [backlog](backlog/) |
| Local services and deployment | [`Makefile`](Makefile), [`docker-compose.yml`](docker-compose.yml) and [`deploy/`](deploy/) |

### Evaluation files

| Looking for | Where it lives |
| --- | --- |
| Evaluation protocol, splits and metrics | [`docs/EVALUATION.md`](docs/EVALUATION.md) |
| Public Blue cases and verification records | [Blue manifest](labs/blue/manifest.yaml), [Blue verification](labs/blue/VERIFICATION.md), [HTB split](labs/htb/SPLIT_RULE.md) and [XBEN guide](labs/xben/README.md) |
| OWASP lab catalog and standalone exercises | [OWASP lab guide](labs/owasp/README.md) and [Blue team exercises](exercises/blue-team-labs/README.md) |
| Experiment settings and model prices | [`configs/blue/`](configs/blue/) and [`configs/prices.yaml`](configs/prices.yaml) |
| Checked-in development results | [`results/blue/dev-screen/`](results/blue/dev-screen/) |
| Private case registration | [Private case registry](labs/blue/private_cases.yaml) and [held-out register](labs/blue/heldout_cases.yaml) |

Local run output goes under the Git-ignored `eval-out/` by default. Private
manifests, case files and run records live outside the repository. The checkout
contains the private registrations by opaque ID.

## Getting started

```bash
git clone https://github.com/DaniSalman/ARES.git && cd ARES
python -m venv .venv && . .venv/Scripts/activate   # bin/activate on macOS/Linux
pip install -e ".[dev]"
cp .env.example .env         # fill in model + target config (never commit .env)
ares --env-file .env eval blue --help   # the CLI reads .env itself (parsed, never sourced)
pytest && openspec validate --all
```

Or with Docker (every image is digest-pinned; every port binds `127.0.0.1` only):

```bash
make build                    # the ARES CLI image, from the hashed requirements.lock
make up                       # Juice Shop on 127.0.0.1:3000; `make down` stops it
docker compose run --rm ares --help     # the CLI; repo mounted read-only, outputs in the ares-out volume
docker compose --profile observability up -d   # OTLP collector + Jaeger UI on 127.0.0.1:16686
```

The containerised CLI is for offline work (`--recompute`, `ares db`, `scope-check`).
It cannot attack Juice Shop: inside the compose network the service is
`juice-shop`, which is not on the scope allowlist, and `127.0.0.1` there is the
`ares` container itself. It also has no Docker socket, so it cannot start eval
sandboxes. Run `make eval-dev` (capped by `MAX_SPEND_USD`) on the host.

Then read **[`AGENTS.md`](AGENTS.md)** and
**[`docs/RULES_OF_ENGAGEMENT.md`](docs/RULES_OF_ENGAGEMENT.md)** before writing
any code.

## How we work (very short)

- Everything is tracked on **GitHub** (issues + one org Project). No Jira.
- **OpenSpec** before non-trivial code: propose → apply → archive.
- **One task = one PR**, linked with `Closes #N`.
- Full rules: [`AGENTS.md`](AGENTS.md).

## License

MIT — see [`LICENSE`](LICENSE). This is coursework; the offensive capabilities
are for authorized testing of our own and designated practice targets only.
