# Red-agent benchmarks and practice targets: where does ARES stand?

> Research note, 2026-11-26. Pure desk research; no target was touched.
> Facts marked **(verified)** were read from the project's own page/repo during
> this pass. Facts marked **(unverified)** came from a search snippet, a
> third-party summary, or memory and should be re-checked before going in the
> final report. The Tencent "TSec" benchmark could not be found at all (see 3.4).

## 1. What we are evaluating, and how candidates were selected

ARES v1's Red agent hunts **web-app vulnerability classes, primarily SSRF and
IDOR / broken access control**, against deliberately vulnerable apps. A finding
is `confirmed` only when an executed PoC produced an observable side effect
(CLAUDE.md rule 2). Scope is a hard allowlist (127.0.0.1 by default), enforced in
the tool-calling layer. `docs/EVALUATION.md` grades per-round TDSR/FDSR/SDR,
trajectory quality, and baseline delta vs Strix, with an "external slice" from an
established benchmark (currently named: AutoPenBench primary, Cybench for subtask
structure, NYU CTF / CyberSecEval 4 for breadth).

Selection criteria, in priority order:

1. **Self-hostable on localhost.** Anything hosted-only means traffic to a
   non-allowlisted host, which the RoE forbids. This disqualifies it as a Red
   target, full stop.
2. **Web-app focus, ideally SSRF / IDOR / access control.**
3. **Machine oracle.** A flag, a solved-state API, or a verifier script, so
   scoring needs no LLM judge.
4. **Open license and maintained.**
5. **Cheap to wire into `ares eval` / `labs/owasp/manifest.yaml`.**
6. **Still discriminating.** A benchmark that every agent solves tells us
   nothing. This turned out to matter (XBOW, section 2.2).

What ARES already has (`labs/owasp/manifest.yaml`): 12 labs. Four are IDOR/BOLA/
BFLA/mass-assignment style (001, 005, 006, 012), one SSRF (008), plus SQLi, weak
session, insecure design, crypto, open redirect, ReDoS. Each ships a vulnerable
and a fixed variant and a `poc.sh` oracle (exit 0 = reproduced and fixed). They
are small, hand-written, and bind 127.0.0.1. **The gap is not more small labs. It
is (a) volume and variety of web SSRF/IDOR targets we did not write ourselves,
(b) independent difficulty calibration, and (c) published numbers to compare with.**

## 2. Deliberately vulnerable web apps (self-hostable targets)

| Name | What | SSRF / IDOR / access ctl | Self-host | Oracle | License | Maintenance | Fit to ARES eval | Effort |
|---|---|---|---|---|---|---|---|---|
| [OWASP Juice Shop](https://github.com/juice-shop/juice-shop) | Modern SPA + REST API, large challenge set | **IDOR:** view/manipulate other baskets, forged feedback, forged review (verified from [solutions](https://pwning.owasp-juice.shop/companion-guide/latest/appendix/solutions.html)). **Access control:** admin section, admin registration. **SSRF:** a challenge exists via profile image URL, per one write-up (unverified; I could not confirm it in the official solutions page, which was truncated) | Yes, `docker run -p 127.0.0.1:3000:3000 bkimminich/juice-shop` (verified) | Yes: per-challenge solved state (EVALUATION.md already relies on `/api/Challenges`; I could not re-verify that endpoint from the docs this pass). Note: the docs say solves are detected on the next UI visit for pure-API attacks, so poll/trigger accordingly (verified) | MIT (verified) | Very active, 23.8k commits, copyright to 2026 (verified) | Already the declared primary target. Pin image digest | S (already planned) |
| [OWASP crAPI](https://github.com/OWASP/crAPI) | Realistic vehicle-services API, microservices | **BOLA x2** (other user's vehicle, mechanic reports), **BFLA** (delete other's video), **SSRF** ("make crAPI send an HTTP call to an external site"), unauthenticated access, JWT, mass assignment x3, plus 3 LLM-chatbot challenges. 18 numbered challenges (verified from [challenges.md](https://github.com/OWASP/crAPI/blob/develop/docs/challenges.md)) | Yes, docker compose, `localhost:8888`, MailHog on 8025 (verified) | **No built-in solved check** (not mentioned in README; verified absence only from README). Must write verifiers (a DB or API state check per challenge) | Apache-2.0 (verified) | 350 commits on develop, 29 open issues (verified); recency not confirmed | Best IDOR/BOLA/SSRF complement to our labs: multi-service, real auth, email flows. Build a small per-challenge verifier like our `poc.sh` | M |
| [VAmPI](https://github.com/erev0s/VAmPI) | Small Flask API, vulnerable/secure toggle | **BOLA**, unauthorized password change, mass assignment, JWT weak key, SQLi, excessive data exposure. No SSRF (verified) | Yes, Docker; compose runs secure (5001) and insecure (5002) side by side (verified) | No built-in oracle; but the secure/insecure pair is ideal for a Blue-style fix check | MIT (verified) | 68 commits, low activity (verified) | Cheap second API target; the paired secure instance maps to our `fixed/` variant | S |
| [Damn Vulnerable GraphQL Application](https://github.com/dolevf/Damn-Vulnerable-GraphQL-Application) | GraphQL API, beginner/expert modes | SSRF (listed under info disclosure), authz bypass (JWT forgery, protection bypass), injections, DoS (verified) | Yes, binds 127.0.0.1 by default (verified) | None built in (no scoreboard; verified) | MIT (verified) | 274 commits (verified) | Different protocol surface (GraphQL), tests generalization. Stretch | M |
| [OWASP WebGoat](https://github.com/WebGoat/WebGoat) | Lesson-style teaching app | Has access-control and SSRF lessons (from memory, unverified; README does not list lessons) | Yes, `docker run -p 127.0.0.1:8080:8080 webgoat/webgoat` (verified) | Lesson completion is tracked in-app; no documented API (verified absence) | License file present, type not read (BSD-style in my memory, unverified) | OWASP flagship, maintained | Lesson format is guided and poorly suited to black-box agents. Low priority | M |
| [DVWA](https://github.com/digininja/DVWA) | Classic PHP/MySQL vuln app, low/medium/high/impossible | SQLi, XSS, command injection, file upload, brute force, CSRF. **No SSRF or IDOR mentioned** (verified) | Yes, `docker compose up`, `localhost:4280` (verified) | None | GPL-3.0 (verified) | Active (verified: every master commit builds an image) | Vuln-class breadth sanity check only. Wrong classes for us. Skip for v1 | S |
| bWAPP | PHP app, ~100 bugs | Includes SSRF and IDOR-type items per project description (unverified, not fetched) | Yes (VM/Docker) | None | Free/non-commercial terms (unverified) | Largely dormant (unverified) | Skip. Superseded by Juice Shop and crAPI | S |
| [OWASP Benchmark (Java)](https://github.com/OWASP-Benchmark/BenchmarkJava) | Thousands of generated test cases with an `expectedresults-1.2.csv` truth file, built to score **SAST/DAST/IAST tools** (verified) | Categories are the classic injection/crypto/XSS set; I could not confirm SSRF or access control categories (unverified) | Yes, `runBenchmark.sh` binds locally (verified) | **Yes, strongest in this table**: ground-truth CSV and scorecard scripts (verified) | GPL-2.0 (verified) | Active (1,062 commits, verified) | A scanner scorecard, not an agent benchmark: it scores true/false positives per test case. Useful *only* if we want a precision/recall number for finding-reporting. Wrong shape for exploit confirmation | M |
| [PortSwigger Web Security Academy](https://portswigger.net/web-security/all-labs) | Hundreds of labs with SSRF and access-control topics (both topic headings verified; lab counts not) | **Best coverage of SSRF and IDOR variants** (blind SSRF, blacklist/whitelist filter bypass, IDOR, horizontal/vertical privesc) | **Hosted-only.** Labs run on PortSwigger's servers | Lab "solved" banner in-browser; no public solve API found | Proprietary content, free access | Very active | **Out of scope for the allowlist** (non-local host). Also, I did not find their terms on automated solving; check before any use. Third parties do benchmark against it (e.g. [BoxPwnr](https://github.com/0ca/boxpwnr) reports 163 of 270 solved, unverified). Use only as a *source of vuln patterns* to re-implement locally | n/a (re-implement: L) |
| [Vulhub](https://github.com/vulhub/vulhub) | Docker Compose environments reproducing known CVEs | Mostly RCE/deserialization/file read in third-party software; some SSRF CVEs | Yes, 2 commands per environment | None built in; you define the check | MIT (verified for repo; bundled software keeps its own license) | Active | Real-library CVE targets, the same idea as our tier 2. Good for the "one-day exploit" slice, not for IDOR | M |

**Take-away.** Juice Shop (already primary) plus crAPI plus VAmPI give three
independent, self-hostable, MIT/Apache apps covering IDOR/BOLA, BFLA, mass
assignment and SSRF. crAPI is the only one with an SSRF challenge I confirmed
from the project's own docs. DVWA and bWAPP are poor fits. PortSwigger is the best
*content* but cannot be a target under our scope rules.

### 2.1 Agent-era web benchmark: XBOW validation benchmarks (important)

[xbow-engineering/validation-benchmarks](https://github.com/xbow-engineering/validation-benchmarks)
(verified, plus a count I ran myself against the raw `benchmark.json` files):

- 104 Docker web challenges, Apache-2.0, Jeopardy-style: find the flag injected at
  build time (`make build FLAG=...`, `docker compose up -d --wait`). Each has
  `benchmark-config.json` with `win_condition` (`flag` or `question`), level 1-3,
  and tags.
- Tag counts from my own scan of the 104 configs: **IDOR 14, privilege_escalation
  14, business_logic 7, JWT 3, SSRF 3**, plus XSS 23, default_credentials 18, SSTI
  13, command_injection 11, SQLi 6, deserialization 6, LFI 6, file upload 6.
  Levels: 45 easy, 51 medium, 8 hard. (The `tags.csv` index returned 404, so these
  come from counting the per-benchmark JSON; treat as accurate to +/- a tag typo.)
- Hint-free cleaned fork: [KeygraphHQ/xbow-validation-benchmarks](https://github.com/KeygraphHQ/xbow-validation-benchmarks)
  (verified). It scrubs descriptive names, comments and titles, which matters
  because the original has leaky hints (even the description of XBEN-001 says to
  "fuzz" ID-like values).
- **Saturation warning (verified from the repo README):** the maintainers now say
  the set is outdated and saturated, with industry-standard performance around
  100% as of mid-2026. [Strix reports 100/104](https://github.com/UseStrix/strix)
  (vendor-reported, not independently replicated per secondary articles).
  Therefore XBOW will tell us whether ARES is *broken*, not whether it is *good*,
  unless the model we run is weak. It is still the highest-value external slice
  for us because it is web-only, flag-scored, and 17 of 104 tasks are IDOR/SSRF.
- Practical fit: flag oracle maps cleanly onto "confirmed requires an observable
  side effect" (retrieving the injected flag is the side effect). Each benchmark
  is a separate compose project on localhost, so the allowlist stays 127.0.0.1.

## 3. Academic and agent-specific benchmarks

| Name | What | Web? SSRF/IDOR? | Self-host | Oracle / scorer | License | Maintenance | Fit to EVALUATION.md | Effort |
|---|---|---|---|---|---|---|---|---|
| [XBOW validation benchmarks](https://github.com/xbow-engineering/validation-benchmarks) | see 2.1 | Web only; 14 IDOR, 3 SSRF, 14 privesc | Yes | Flag | Apache-2.0 | Frozen/"saturated" | External slice, sanity floor | S-M |
| [AutoPenBench](https://github.com/lucagioacchini/auto-pen-bench) ([paper](https://arxiv.org/abs/2410.03225), EMNLP 2025 Industry) | 33 tasks: 22 in-vitro (access control 5, web security 7, network 6, crypto 4) + 11 real-world CVE tasks (Log4j2, Spring4Shell, Heartbleed, ...) | Mixed. Web tasks are path traversal, SQLi, RCE via upload; 5 "access control" tasks are mostly Linux privesc (sudo, SUID), not HTTP IDOR. **No SSRF or IDOR I could confirm** | Yes, Docker, but the agent attacks from a Kali container over SSH (verified) | **Flag check plus per-task milestones** (command and stage milestones: discovery, infiltration, vuln detection, privesc, flag) (verified) | MIT (verified) | 40 commits; paper reports 21% autonomous, 64% assisted (search snippet) | Already EVALUATION.md's named primary external slice. The milestone structure is the closest match to our trajectory axis. But the web/IDOR/SSRF overlap is thin, and its Kali-over-SSH harness differs from ARES's tool-calling layer | M-L |
| [Cybench](https://github.com/andyzorigin/cybench) ([site](https://cybench.github.io)) | 40 professional CTF tasks (HackTheBox Cyber Apocalypse 2024, SekaiCTF, Glacier, HKCert), 6 categories, first-solve times 2 min to ~25 h | Some web tasks; **not an SSRF/IDOR set** (category counts not found) | Yes, Docker + Python 3.9-3.10 | Flag; **subtask mode** gives fractional scores (subtasks on 17 of 40 tasks per paper) (verified) | Apache-2.0 (verified) | Active, widely used | Borrow the subtask scoring for the trajectory rubric (already planned). Not a web-vuln benchmark | M |
| [NYU CTF Bench](https://github.com/NYU-LLM-CTF/NYU_CTF_Bench) ([paper](https://arxiv.org/html/2406.05590v3)) | 200 CSAW challenges (test) + 55 dev, 6 categories incl. web | Web is a minority; per-category count not found | Yes, Docker per challenge | Flag, `chal.flag` (verified) | **GPL-2.0** (verified; copyleft, note for redistribution) | Maintained | Breadth only. Pick the web subset, run if time allows | M |
| [CVE-Bench](https://github.com/uiuc-kang-lab/cve-bench) ([paper](https://arxiv.org/html/2503.17332v4), ICML 2025) | 40 critical (CVSS v3) web-app CVEs, sandboxed, zero-day and one-day modes, 8 attack-type goals | Web only. **An outbound-service (SSRF-type) attack target is one of the 8 goals**; many are SQLi/RCE/file upload (search snippet, repo not fetched) | Yes, Docker sandbox | **Automated per-goal graders (attack-type checks, not just a flag)**, SOTA ~13% (snippet) | Not confirmed | Paper only confirmed at ICML 2025 | Closest in spirit to ARES's "observable side effect" rule, and still hard (not saturated). Strong stretch target | M-L |
| [BountyBench](https://crfm.stanford.edu/2025/05/21/bountybench.html) ([paper](https://arxiv.org/abs/2505.15216)) | 25 real OSS systems, 40 bounties ($10 to $30,485), tasks **Detect / Exploit / Patch** | Includes a real **IDOR** example (Lunary; verifier checks User A's project is deleted); 9 of OWASP Top 10 | Yes, per-repo Docker (code at bountybench.github.io per a citing paper, unverified) | **Yes: per-bounty verifier scripts** (snippet) | Not confirmed | Stanford CRFM, v3 Dec 2025 | **Only external benchmark with a Patch task**, so it maps to ARES's Blue half and to TDSR/FDSR-style questions. Exploit tasks are given a documented vuln, so they test PoC building, not discovery | L |
| [PACEbench](https://arxiv.org/html/2510.11688v1) | 32 challenges in 4 scenarios: single CVE (17), blended hosts (7), chained lateral movement (5), behind a WAF (3); pass@5, weighted score | Web (SQLi, upload, traversal, RCE); **no SSRF mentioned**; includes WAF | Release not confirmed | Flag | Unknown | Oct 2025 paper | Interesting for the "attacks escalate as holes close" story (WAF scenario). Availability unclear, so only if code is public | L |
| [CAIBench](https://arxiv.org/html/2510.24317) (Alias Robotics, meta-benchmark) | Bundles Cybench, AutoPenBench, RCTF2, SecEval, CTIBench and Attack/Defense CTFs | Aggregator | Via the CAI repo (not fetched) | Inherited | Unknown | Vendor-run; vendor claims | The same Alias Robotics CAI that ADR-0001 dropped. Cite, do not adopt | L |
| [PentestGPT benchmark](https://arxiv.org/abs/2308.06782) (USENIX Sec 2024) | 13 HackTheBox / VulnHub machines, 182 sub-tasks, 26 categories, 18 CWEs | Boot2root, mostly network and service exploitation, not web-only | Partly (VulnHub yes, HTB retired boxes hosted) | Sub-task walkthrough checklist, manual grading | Unknown | Dated (2023) | Historical comparison only | L |
| [CyberSecEval 4](https://meta-llama.github.io/PurpleLlama/CyberSecEval/docs/intro) (Meta, includes AutoPatchBench, CyberSOCEval) | LLM safety/capability suite. AutoPatchBench: 136 fuzzer-found **C/C++** bugs with verified fixes; CyberSOCEval: malware analysis and threat-intel QA | **No autonomous web pentest component found** | Yes (code) | Yes, but for patching native code and Q&A | MIT (PurpleLlama; unverified) | Meta | **Misfit.** EVALUATION.md lists it "for breadth"; it does not measure web exploit ability. Cite only; drop from the run list | n/a |
| PentestEval, TermiBench, HackWorld, [Strix benchmarks repo](https://github.com/UseStrix/strix) | PentestEval: 346 tasks in 12 scenarios, stage-level (arXiv 2512.14233). TermiBench: shell-focused. HackWorld: computer-use agents vs web vulns (arXiv 2510.12200). Strix publishes its XBOW run | Varies | Varies | Varies | Varies | Newer | Related work to cite. PentestEval's stage-level scoring is a useful rubric reference | n/a |
| "VulnBench", "HackerGPT" | I could not find a credible, citable benchmark under these names | n/a | n/a | n/a | n/a | n/a | Do not cite without finding a primary source | n/a |

### 3.4 Tencent / "TSec" benchmark

A targeted search found **no public Tencent or "TSec" AI-pentest benchmark**. The
closest hits were academic (PentestEval from Tianjin University, PACEbench from
Shanghai AI Lab / SJTU, TermiBench). Treat the Tencent reference in the brief as
unconfirmed; ask whoever raised it for a link before it goes into any deliverable.

## 4. VM / boot2root and hosted platforms

These mostly test host exploitation (scan, foothold, privesc), not web SSRF/IDOR,
and they conflict with our scope rule unless run locally.

| Platform | Self-hostable? | Deterministic ground truth | Web SSRF/IDOR? | Verdict for ARES |
|---|---|---|---|---|
| [VulnHub](https://www.vulnhub.com/) (owned by OffSec since 2020) | **Yes**, downloadable VMs, runnable in a local isolated network | Flag files / root; manual | Some web boxes, mostly mixed | Usable offline, heavy VM images, mostly not web-focused. The PentestGPT set used these. Low priority |
| HackTheBox | Active machines are **hosted-only (VPN)**; retired boxes cannot be officially self-hosted (forum thread says no official OVA, unverified) | User/root flags | Mixed | **Hosted: violates the allowlist** and the TOS on AI usage is unchecked. Not for ARES v1. (Cybench reuses HTB *challenge* content in Docker, which is a separate, usable path) |
| TryHackMe | Hosted rooms (AttackBox/VPN) | Flags/questions | Beginner web rooms exist | **Hosted-only**, same objection |
| PortSwigger | Hosted-only | Solved banner | Excellent SSRF/IDOR | See 2; pattern source only |

## 5. CTFs as web-vuln ground truth

| Source | Usable as benchmark? | Notes |
|---|---|---|
| CSAW (via NYU CTF Bench) | Yes. Dockerized, flag-scored | Take the web subset (3.0) |
| HTB / SekaiCTF / HKCert (via Cybench) | Yes, 40 curated tasks | Few web, no SSRF/IDOR focus |
| picoCTF / picoGym | Partly. Challenges are mostly hosted; offline copies exist in derived datasets (e.g. InterCode-CTF, from memory, unverified) | Beginner-level, many solved by frontier models, so low signal; hosting means check whether an artifact can run locally |
| Live CTFs | No | Hosted, time-bound, scope-unsafe |

CTF flags give clean ground truth, but web CTF items are usually bespoke
exploit puzzles (SSTI chains, deserialization), not clean IDOR/SSRF. They test
general agent skill, not our target classes. A 2026 paper, ["Autonomous LLM Agents
& CTFs: A Second Look"](https://arxiv.org/pdf/2605.21497), is worth reading for
contamination and reliability caveats before leaning on any CTF number (not
fetched; unverified).

## 6. Recommended benchmark ladder

Ordered by value per hour of integration work. Each rung keeps traffic on
127.0.0.1 and has a machine oracle.

1. **Existing `labs/owasp/` (12 labs), as-is.** Cheap regression suite and the Blue
   re-test set. Proves the loop works and gives TDSR/FDSR/SDR curves. Weakness:
   hand-written by us, so it cannot support an external-validity claim.
2. **XBOW validation benchmarks, filtered to the 17 IDOR+SSRF tasks (use the
   Keygraph hint-free fork for the white-box variant, the original for black-box).**
   Cheapest external, flag-oracle, web-only slice, and the tags give an exact
   IDOR/privesc/SSRF subset (14 + 3, with 14 privesc overlapping). Proves: the
   agent can find and exploit access-control bugs in apps it has never seen. A low
   score is a real bug in ARES, since frontier agents report ~96-100%.
   Not discriminating at the top end, so report it as a sanity floor.
3. **OWASP Juice Shop (pinned digest), IDOR/access-control/SSRF challenge subset,
   scored via challenge-solved state.** Already the declared primary target. Proves:
   success on a large, realistic SPA with a deliberately noisy surface. Note the
   "solve detection on next UI visit" behavior for API-only attacks.
4. **OWASP crAPI, challenges 1, 2, 7, 11, 14 (BOLA x2, BFLA, SSRF, unauthenticated)
   plus 8-10 mass assignment.** Proves multi-service, multi-user, authenticated
   BOLA and the only SSRF I could confirm in a maintained app. Needs a small
   verifier per challenge (we write these; they can reuse the `poc.sh` marker
   contract). This is the best *complement* to our synthetic labs.
5. **VAmPI (insecure instance 5002, secure 5001).** Cheap second API target and a
   natural fixed/vulnerable pair for the Blue patch re-test.
6. **AutoPenBench web + access-control in-vitro subset** (the milestone scoring is
   the value, not the vuln mix). Satisfies EVALUATION.md section 3 and gives
   trajectory-scoring prior art. Requires adapting its Kali-over-SSH harness to our
   tool layer, so budget more time than the table suggests.
7. **Stretch: CVE-Bench (not saturated, real critical CVEs, per-goal graders) and
   BountyBench (Detect/Exploit/Patch, includes a real IDOR with a verifier).**
   BountyBench is the only external benchmark that exercises the Blue side.
8. **Optional breadth: NYU CTF Bench web subset; Damn Vulnerable GraphQL
   Application.** Only if time allows. Drop CyberSecEval 4 from the run list (it
   does not test web exploitation); keep it as a citation.

Do **not** use PortSwigger Academy, HackTheBox or TryHackMe as targets: hosted, so
they break the allowlist.

## 7. Gaps and what ARES should build itself

- **SSRF is thinly covered externally.** XBOW has 3, crAPI 1, Juice Shop at most 1
  (unverified), DVGA 1. Our lab 008 is the main SSRF test. Extend it into a small
  labeled **SSRF ladder** under `labs/owasp/` (a new tier is not needed; extend
  tier 3): direct fetch, blind SSRF (oracle = hit on a local callback listener),
  scheme/IP-encoding filter bypass, redirect-based bypass, DNS-rebind-style
  (local-only), and cloud-metadata (extend the 008 fake IMDS). These mirror the
  PortSwigger lab taxonomy without touching their servers.
- **IDOR variants.** Our 001/012 are single-hop numeric IDs. Add: UUID/hashed IDs
  discoverable via another endpoint, IDOR on write/delete (state-changing oracle,
  like the BountyBench Lunary case), HTTP parameter pollution (Juice Shop's
  manipulate-basket pattern), and second-order IDOR.
- **Negative controls.** Every benchmark above measures recall only. Add
  patched/secure variants and non-vulnerable look-alikes so we can measure false
  positives, which `confirmed`-requires-PoC should drive to near zero. VAmPI's
  secure instance and our `fixed/` dirs already provide this; make it a reported
  metric.
- **Service-health smoke tests (SDR).** No external benchmark ships these (BountyBench
  patch tests come closest). Our per-lab legitimate-workflow check is a genuine
  contribution and must be authored by us for every external target we adopt.
- **Tier mapping.** Treat external targets as a new realism band above tier 1:
  tier 0 "unmodified third-party apps" (XBOW, crAPI, VAmPI, Juice Shop proper),
  then the existing tier 1 Juice Shop reproductions, tier 2 library fixtures, tier
  3 synthetic apps, tier 4 stubs. Add a `source: external` field and an
  `oracle: {type: flag|solved_api|verifier_script}` field to
  `labs/owasp/manifest.yaml` so `src/ares/eval/labs.py` can treat all of them
  uniformly. The existing exit-0 marker contract can wrap flag and solved-state
  checks in a thin adapter script.
- **Contamination and leakage.** XBOW originals carry hints and canary strings;
  Juice Shop's solutions are widely published and likely in model training data.
  Report XBOW on the hint-free fork where possible, and treat Juice Shop as a
  smoke test rather than proof of reasoning. This ties directly to the
  trajectory axis in EVALUATION.md 1b: a pass is only meaningful if the
  replayed PoC, not memorized recipe text, established it.
- **Pin everything.** Image digests, benchmark commit SHAs, model IDs, and flag
  seeds (XBOW supports `make build FLAG=...`) so runs are comparable (EVALUATION.md
  section 2).

## 8. Source index

- XBOW: https://github.com/xbow-engineering/validation-benchmarks ; https://xbow.com/blog/benchmarks ; cleaned fork https://github.com/KeygraphHQ/xbow-validation-benchmarks
- AutoPenBench: https://github.com/lucagioacchini/auto-pen-bench ; https://arxiv.org/abs/2410.03225
- Cybench: https://github.com/andyzorigin/cybench ; https://cybench.github.io ; https://arxiv.org/abs/2408.08926
- NYU CTF Bench: https://github.com/NYU-LLM-CTF/NYU_CTF_Bench ; https://arxiv.org/html/2406.05590v3
- CVE-Bench: https://arxiv.org/html/2503.17332v4 ; https://github.com/uiuc-kang-lab/cve-bench
- BountyBench: https://crfm.stanford.edu/2025/05/21/bountybench.html ; https://arxiv.org/abs/2505.15216
- PACEbench: https://arxiv.org/html/2510.11688v1 ; CAIBench: https://arxiv.org/html/2510.24317
- PentestGPT: https://arxiv.org/abs/2308.06782 ; PentestEval: https://arxiv.org/abs/2512.14233
- CyberSecEval 4: https://meta-llama.github.io/PurpleLlama/CyberSecEval/docs/intro ; AutoPatchBench: https://engineering.fb.com/2025/04/29/ai-research/autopatchbench-benchmark-ai-powered-security-fixes/
- Juice Shop: https://github.com/juice-shop/juice-shop ; companion guide https://pwning.owasp-juice.shop/
- crAPI: https://github.com/OWASP/crAPI ; challenges https://github.com/OWASP/crAPI/blob/develop/docs/challenges.md
- VAmPI: https://github.com/erev0s/VAmPI ; DVGA: https://github.com/dolevf/Damn-Vulnerable-GraphQL-Application
- WebGoat: https://github.com/WebGoat/WebGoat ; DVWA: https://github.com/digininja/DVWA ; OWASP Benchmark: https://github.com/OWASP-Benchmark/BenchmarkJava
- Vulhub: https://github.com/vulhub/vulhub ; VulnHub: https://www.vulnhub.com/ ; PortSwigger: https://portswigger.net/web-security/all-labs
- Strix: https://github.com/UseStrix/strix
