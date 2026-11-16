# Historical audit — superseded

This is the earlier 24-test review, retained for history. Its flat-policy and resource-limit findings describe the previous edition, not the final code. Use ../AUDIT.md and ../SOURCE_GUIDE.md for the current assessment.

# Security review of the learning package

## Verdict

The package contains real vulnerable data flows, but the original syntax-only validation was not sufficient evidence that every lab was reproducible or every patch complete. The application fixes for TwoMillion, Cap and MakeSense address their modeled root causes. DoubleTake's original authentication example was too hard-coded. Garfield and Odori remain deliberately limited models/mitigations; neither establishes that a real AD domain or deployed scheduled job is fully repaired.

An authorization `if` is not automatically a bad patch. The important question is whether it enforces a general invariant using trusted information at every sensitive operation. A check for one attacker string is fragile. A rule that requires the authenticated actor to own an object, on every route that exposes it, is the necessary security mechanism.

The original package and ZIP are preserved. This audited edition improves the weak examples and validation, and includes the actual review evidence. No HTB system was contacted. No reproduction Bash script, shell payload, poisoned bytecode, browser script, AD operation or container escape was executed. Offline tests did invoke local handler functions using synthetic inputs; command/network calls were blocked or intercepted. The Odori loader executed only the original digest-verified, benign helper source.

## Assessment by lab

| Lab | Is the vulnerability present in the example? | Does the patch address its cause? | What remains outside that conclusion? |
|---|---|---|---|
| TwoMillion | Yes: member-controlled role reaches the admin route, and username enters a real shell command. The command sink was intercepted, not executed. | Yes for both modeled flaws: privileged fields cannot mutate through the profile route, and the patched VPN route has no shell/process call. | Real VPN generation, credential reuse and kernel escalation are not repaired by this app sample. |
| Cap | Yes: the unpatched handler returns another owner's capture in offline checks. | Yes for modeled IDOR: tenant AND owner/same-tenant-admin applies to metadata and download. | The separate CAP_SETUID problem is a host configuration issue; no capability remediation was applied. |
| MakeSense | Yes: unescaped stored HTML exists, and a written `.py` file reaches the interpreter hook. That hook was blocked. | Yes for these sinks: encode text at rendering; generate storage IDs; serve private text without an interpreter route. | No browser execution, actual OCR/PHP stack, WordPress privilege chain, or root-worker deployment was tested. |
| DoubleTake | Yes in the simplified models: error sentinel equality authenticates a disabled record; an attacker-written helper reaches the worker. | The decoder removes helper execution. The revised authenticator now verifies general account records and separate enabled state instead of whitelisting one username. | This does not reproduce OpenSSH's salt/cache behavior, issue a login session, or validate an actual Docker daemon patch. |
| Garfield | Yes as a policy model: support-controlled code reaches a reviewer worker hook; support can change a flat replication allow list. | Correct inside that model: deployment-owned scripts and deny-first policy stop the represented paths. | Flat strings are not nested AD group membership, inherited ACLs, effective rights, RODC caching, or Kerberos. Whole-domain remediation is unproven. |
| Odori | The normal loader and timestamp-cache manipulation form a credible static CPython path. The malicious cache proof was not run. | The patched single-helper loader authenticates source bytes and compiles those exact bytes, bypassing that cache. | This does not correct writable code/cache permissions, protect arbitrary imported dependencies, or prove root-job isolation. |

“Addresses the cause” here is scoped to the reviewed code and its trust assumptions. It is not a claim that the entire application is free of other weaknesses.

## Findings in the original package

### 1. High impact on test reliability: optimization could erase security assertions

**Original location:** `shared/http_lab.sh`, lines 58–89; additional assertions in `odori/reproduce.sh`.

The Bash checks delegate decisions to Python `assert`. With `PYTHONOPTIMIZE` or `-O`, Python can remove those assertions. A mismatched JSON response or instance nonce could therefore be accepted. This is a false-confidence problem in the verifier, not a bypass in the patched application.

I evaluated only the read-only check snippets against deliberately incorrect fixture responses. The original checker rejected the mismatch normally but accepted it when compiled at optimization level 2. The revised checker rejected it at both levels. See `review/checker-regressions.json`.

**Change:** replace native assertions with explicit failure exits; use `-E` for Python invocations so inherited Python settings do not change the reproduction; keep exact JSON types. These checks were also tested under optimization. [Python assert semantics](https://docs.python.org/3/reference/simple_stmts.html#the-assert-statement).

### 2. Medium: the command-injection proof accepted a reflected marker

**Original location:** `twomillion/reproduce.sh`, lines 19 and 30.

Searching the response for `INJECTION_PROVED` is insufficient because a renderer that simply returns the submitted username would include that string without executing a command. The original vulnerable source really does contain a shell sink; the weakness is in the evidence assertion.

**Change:** require the exact parsed `output` value `VPN:alice\nINJECTION_PROVED`, which distinguishes the shell's interpreted output from the literal injected input. A read-only fabricated reflection response passes the original substring check and fails the new exact check. This is recorded in `review/checker-regressions.json`; no injected command was executed.

### 3. Medium: DoubleTake authentication was a one-account shortcut

**Original location:** `doubletake/patched.py`, lines 14–27.

`account == "active-worker" and valid` blocks the example disabled account, but it encodes the allowed identity in source instead of representing account state. It neither demonstrates general account lookup nor shows how disabled accounts with otherwise-correct credentials are handled. This was not an observed bypass of that exact tiny program; it was an inadequate patch example for learning reusable authentication design.

**Change:** server-owned immutable credential records carry `enabled`, salt and verifier bytes; the verifier validates record shape, rejects error/sentinel outputs, compares the computed digest, and enforces enabled state. Two independent active accounts and a disabled account with a correct password are tested. Renaming an account preserves behavior; disabling it prevents authentication. Verifier exceptions and bad return values fail closed. This remains a teaching authenticator, not a production account/session system.

### 4. Medium: the vulnerable decompression baseline did not actually decompress

**Original location:** `doubletake/vulnerable.py`, lines 20 and 38–40.

The original trusted helper only printed `TRUSTED_DECOMPRESSOR`, while the patched branch decoded the uploaded data. The executable-origin flaw existed, but there was no equivalent legitimate workflow to preserve across the two versions.

**Change:** the vulnerable trusted helper now decodes the XZ fixture passed on stdin. The revised Bash script checks normal decompression before replacing it. The patched path stays in-process and never consults container-controlled helpers, including a helper planted through some other route. The trusted vulnerable helper was parsed and its invocation inspected; it was not launched in this review.

### 5. Medium, separate availability issue: the server timeout did not bound client reads

**Original location:** `shared/serve.py`, line 82, with the blocking body read at line 51.

`server.timeout = 5` is not an accepted-socket read deadline when using `serve_forever()`. A slow client could hold the single-threaded local service waiting for data. [Python server documentation](https://docs.python.org/3/library/socketserver.html#socketserver.BaseServer.serve_forever).

**Change:** set a five-second inactivity timeout on accepted sockets. This is a limited correction, not a total request deadline or complete slow-client defense. The timeout change was reviewed statically; no live HTTP tests were run. The teaching server still lacks production rate limits and concurrency controls.

### 6. Scope limitation: a flat AD model cannot establish complete delegation repair

**Original locations:** `garfield/patched.py`, lines 9–11 and 37–49.

The direct role and deny checks are valid for the flat objects implemented. However, no group graph or directory access-check engine exists here. A real principal may inherit privileges or belong to allowed and protected groups through nested paths. Testing literal names does not validate those relationships.

**Disposition:** retained as a clearly labeled policy model. The offline tests cover support writes, overwriting an approved script name, unknown script selection, and protected groups already present in the allow list. No full-AD claim is made. Actual repair requires inspecting and correcting effective ACLs, script storage, password-reset rights and RODC policies, then validating in an authorized domain.

### 7. Scope limitation: Odori's loader fix does not restore deployment integrity

**Original location:** `odori/patched.py`, lines 13–21; deployment examples under `hardening/`.

The digest check is not a silly special case: a protected release digest authenticates the bytes before execution. Compiling that same buffer closes the check/use gap for that helper. But the digest, loader, runtime and dependencies must remain trusted. The sample does not provision administrator ownership, remove existing attacker-controlled artifacts, or validate a whole dependency graph.

**Change:** refactor the loader into an import-safe function so it can be tested directly. Verified source is still compiled exactly once; changed source is rejected before compilation. The original benign helper was exercised with an invalid, unused cache file present. A real poisoned cache was neither generated nor executed by these review tests.

**Disposition:** focused mitigation, not complete operational remediation. The supplemental archive-writing function and service/SSH/PowerShell configuration examples received syntax/text review only, not platform deployment tests.

## Why the stronger fixes work

**TwoMillion:** the security property is “profile input cannot write privilege-bearing attributes” plus “a username never reaches a command interpreter.” The username regex is a schema constraint, not the primary command-injection defense. Even a new shell metacharacter cannot execute through the patched rendering path because there is no shell invocation there. A legitimate admin is tested separately so an authorization failure cannot hide a command-sink bug.

**Cap:** the rule is `same tenant AND (owner OR tenant admin)`, based on the server's actor and object records. Both routes use it. The complete fixture matrix covers all six actor choices, all four tested IDs, and metadata/download. Removing either tenant or ownership enforcement in memory is detected. UUIDs or hidden links would not substitute for this rule.

**MakeSense:** untrusted text is escaped at the HTML text sink. Tests cover script tags, event-handler markup, SVG, srcdoc, entities, closing tags and ordinary multilingual text. Parsed output contains only the intended title/article elements and preserves the input as text. This is structural evidence, not browser proof. The export route never turns a client filename into a storage path and never interprets the saved data. Ordinary exports still work. [Python HTML encoding behavior](https://docs.python.org/3/library/html.html#html.escape).

**DoubleTake:** authentication decisions are a function of a trusted account record and a verifier result, not a special username. Decompression remains independent of uploaded executable files. Tests verify malformed/truncated/trailing/concatenated streams, exact output-size boundaries, invalid UTF-8 and a pre-existing untrusted helper. Memory and output caps are set, but no general CPU quota or archive extraction subsystem is claimed. [Python LZMA decoder controls](https://docs.python.org/3/library/lzma.html#lzma.LZMADecompressor).

**Garfield:** blocking code publication from the application is legitimate if publication belongs to a protected release pipeline. That is removal of a dangerous capability, not preservation of every former feature. The pipeline is not implemented in this model, so its security cannot be inferred from the 403 response.

**Odori:** verification followed by compilation of the same trusted byte buffer is meaningful defense for this specific helper. It should accompany protected deployment ownership and least privilege. Protecting only one loader does not justify trusting arbitrary other imports.

## Checks actually performed

- Original ZIP CRC, file manifest and extracted-file equality: passed before editing. The original remained unchanged.
- 19 Python files parsed against Python 3.10 grammar and compiled at optimization levels 0 and 2, without execution in the static pass.
- 9 Bash files parsed with `bash -n`; 15 embedded Python chunks parsed/compiled too.
- ShellCheck 0.11.0: all 9 Bash files checked, including sourced helpers; zero findings.
- Ruff 0.12.0: no E9, F or B findings in the audited edition. Security-rule findings remain intentionally visible and are explained in `review/lint-triage.md`.
- 24 offline test methods with 222 subtest cases: passed on CPython 3.13.7, both normally and under `-O`.
- Six deliberately weakened variants, created only in memory: all detected. They remove tenant enforcement, remove ownership enforcement, remove HTML escaping, ignore disabled state, accept verifier failure, or skip source integrity verification.
- Embedded verification snippets were additionally compiled at optimization level 2 and checked against matching and mismatching responses.

The 222 subtests are parameterized cases, not 222 independently discovered vulnerabilities. The six mutation cases are selected checks of test sensitivity, not exhaustive mutation coverage. Tests use reviewed local modules and instrumentation; they are not an OS isolation boundary for arbitrary hostile code.

## Remaining limits

No HTTP routing/transport integration, browser runtime, Windows AD, SSH/musl integration, Docker daemon, kernel behavior or privileged deployment was validated. The core application still uses temporary in-memory state and fixture identities. The public message list and export storage have no aggregate quota, the credential endpoint has no production rate limiting, and the server is intentionally minimal. These are separate residual concerns, not proof that the listed root-cause fixes failed.

The main distinction is: **the reviewed patches can close their named code paths without making the complete original HTB attack chain—or a production deployment—fully fixed.** The reports and validation now state this explicitly.

## Re-run the review without running exploits

From this audited package's directory:

```bash
python3 -E -B tests/check_static.py --json review/static.json
python3 -E -B tests/check_security.py --json review/behavior.json
python3 -E -B -O tests/check_security.py --json review/behavior-optimized.json
```

The static script invokes `bash -n` only. The behavioral runner blocks process/network calls, uses temporary local files, intercepts dangerous sinks, and executes only the original verified Odori helper. These commands do not run `reproduce.sh` or `reproduce_all.sh`.

Evidence files under `review/` contain the observed results, tool findings, the baseline fingerprint and a source diff from the original edition. The separate reproduction scripts remain available for you to run when desired.
