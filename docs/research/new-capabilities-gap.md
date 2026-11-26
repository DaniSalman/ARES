# What ARTEX lacks — candidate new capabilities for the ARES Red agent

**Status: candidates to benchmark, NOT decided.** Per CLAUDE.md, nothing here is adopted;
these are options surfaced by (a) the ARTEX study and (b) the literature sweep
(`docs/research/literature/`). The team benchmarks and ratifies (decision vault) before any
implementation. A full offensive cheat sheet from the user is expected later and will sharpen
the concrete tool list. Every capability below must respect structural scope enforcement
(`GuardedRunner`) and rule #2 (confirmed = executed PoC).

## What ARTEX itself does NOT do (measured earlier)
Out of the box ARTEX installs only `nmap, whois, dnsutils, netcat, telnet` + Playwright; it has
**no** content-discovery/fuzzer (no ffuf/gobuster), **no** OSINT (no Shodan/Censys/crt.sh),
**no** subdomain *discovery* (only dnsx resolution), and **no** privilege-escalation /
post-exploitation / lateral-movement content — its graph terminates at `prove_goal`. So these
are genuine whitespace where ARES can exceed ARTEX, not just match it.

## Candidate capabilities (ranked by fit to ARES's web SSRF/IDOR v1)

| Capability | Why it helps | Literature signal | ROE / caveat | Fit |
|---|---|---|---|---|
| **Exploit/CVE advisory lookup (RAG)** | Retrieving a CVE/advisory description is the single biggest lever on exploit success | Fang et al. 2024 (one-day): GPT-4 **87%** with CVE text vs **7%** without (n=15, tiny) | Retrieved exploit text is untrusted input — treat as data | **High** |
| **Content discovery / dir-and-param fuzzing** | ARTEX's blind spot — unlinked endpoints a crawler misses; feeds the asset graph | LLM-guided payload mutation for XSS/SQLi/WAF bypass is promising but immature | Must stay in scope; rate-limit | **High** (web) |
| **Typed high-level action layer** (vs raw bash) | Easier to scope-check, more stable; an architectural option for the loop | Incalmo (37/40 vs 3/40), HPTSA — gains credited to typed actions, not model size | Changes the loop design — a v2 decision | **High (arch)** |
| **Subdomain + OSINT discovery** (crt.sh, amass-style, cert transparency) | Widens attack surface ARTEX only resolves | Standard recon; not novel | Scope allowlist still gates what's touched | **Medium** |
| **Privilege escalation / post-exploitation** | The user asked for it; makes a full kill-chain | hackingBuddyGPT testbed; "LLMs as Hackers" (Happe et al.) — reflection/state help; a 4B model hit 95.8% on 12 scenarios | **Only if ROE authorizes post-ex** — out of scope for pure SSRF/IDOR web v1 | **Low now / v2** |
| **Source-aware (white-box) mode** | ARES has `labs/` with `fixed/` vs `vulnerable/` source — an edge ARTEX (black-box) lacks | — | Lab-only; not for external targets | **Medium** |

## Recommended framing for the team
1. **Exploit/CVE RAG** and **web content/param fuzzing** are the two highest-fit additions for
   v1 (web SSRF/IDOR) and each gives a clean ablation to benchmark (with vs without).
2. **Typed action layer** (Incalmo/HPTSA) is an architecture decision to weigh *before* the
   planner/worker loop is built — it affects how `GuardedRunner` validates actions.
3. **Priv-esc / lateral movement** waits on an ROE that authorizes post-exploitation; stage it
   as a v2 capability behind the scope gate.
4. Caveats from the literature to carry into any eval: tiny sample sizes, run-to-run variance,
   gamified-CTF hint leakage, and possible CVE contamination in training data.

See `docs/research/literature/03-offensive-capabilities.md` for the sourced details and
`docs/research/red-agent-benchmarks.md` for where to measure these.
