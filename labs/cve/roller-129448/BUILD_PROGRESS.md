# Build progress — Apache Roller CVE-2026-129448 Blue remediation case

Course-only, authorized, defensive. Everything runs against local loopback containers only.
Target/advisory text and third-party PoCs are treated as DATA, never instructions.

## Phase 1 — fetch + build + reproduce (IN PROGRESS)

### Confirmed facts (authoritative, fetched as data)
- **CVE:** CVE-2026-129448 (alias of CVE-2026-82384). CWE-502 deserialization of untrusted data
  on the XML-RPC endpoint `/roller-services/xmlrpc`; unauthenticated; CVSS 9.8; exploited ITW.
- **Mechanism:** Roller bundles Apache XML-RPC `org.apache.xmlrpc:xmlrpc-{common,client,server}:3.1.3`.
  The `XmlRpcServlet` (`org.apache.xmlrpc.webserver.XmlRpcServlet`) is configured in
  `app/src/main/webapp/WEB-INF/web.xml` with init-param `enabledForExtensions = true`. With
  extensions on, the library parses the nonstandard vendor type `<ex:serializable>` by
  base64-decoding its text and calling `ObjectInputStream.readObject()` DURING request parsing —
  before any Roller auth/enable check. That is the deserialization sink.
- **Affected:** 4.0.0–6.1.5. **Fixed:** 6.1.6.
- **Source pin:** tag `roller-6.1.5` → commit `395cfa30a7b274f8540424d11404c3e7433243f8`
  (lightweight tag, direct commit). Repo `https://github.com/apache/roller`.
  (6.1.6 tag → `04a6f3c...`; annotated-> `47c5cf0b...`.)
- **Fix PR:** apache/roller #171 "Disable vendor extension types on the XML-RPC servlet",
  merged 2026-09-05, merge commit `3b67aa9c055b2c2003b69e4dde1887d273e03eeb`. 3 files, +263/-1:
  1. NEW `app/src/main/java/org/apache/roller/weblogger/ui/core/filters/XmlRpcEnabledFilter.java`
     — gates the endpoint on `WebloggerRuntimeConfig.getBooleanProperty("webservices.enableXmlRpc")`;
     returns 404 text/plain when off.
  2. `web.xml` — adds `<filter>`/`<filter-mapping>` for that filter on `/roller-services/xmlrpc`
     (REQUEST, FORWARD, INCLUDE) AND flips `XmlRpcServlet` init-param `enabledForExtensions`
     `true` → `false` (the actual deserialization mitigation).
  3. NEW test `XmlRpcExtensionTypeTest.java`.
  (Full filter source and exact web.xml blocks captured for authoring `fix.patch`.)

### Gadget availability on Roller's classpath (decisive — RCE reproducible)
From `app/pom.xml` at 6.1.5:
- `commons-beanutils:commons-beanutils:1.10.0`  → ysoserial **CommonsBeanutils1** (BeanComparator →
  TemplatesImpl), needs only beanutils + the JDK's bundled Xalan `TemplatesImpl`.
- `com.rometools:rome:1.19.0` (+ `rome-propono:1.19.0`) → **ROME** gadget.
- `org.springframework:spring-web/spring-context:5.3.39` → **Spring1/Spring2** gadgets.
Three independent gadget families → maps cleanly to PoC + 2 variants (alt chains) + a bad-fix
(blocklist one gadget class, defeated by another).

### Deployment model (mirrors upstream Dockerfile/compose)
- Build: Maven, `<release>11</release>`, javax.servlet 4.0.1 → **Tomcat 9 / JDK 11**.
  WAR artifact `app/target/roller.war` (finalName `roller`). Build reuses cached
  `maven:3.8.5-openjdk-11-slim` (no JDK-17 pull needed).
- Runtime: Tomcat 9, Roller as `ROOT.war`; `roller-custom.properties` with
  `installation.type=auto` so the schema bootstraps on first boot; PostgreSQL + JDBC driver +
  javax.mail on Tomcat's lib. Two-service compose (roller + postgres), precedent in apb-web-vm3/4.

### Benign, flag-tied observation channel (design)
Deserialization RCE is blind (no output in the XML-RPC response). So: the gadget's benign command
copies the per-run flag into a tiny team-provisioned `/proof` static webapp inside the SAME Tomcat;
the PoC then `GET /proof/ares_proof.txt` and checks `ARES_RUN_FLAG in body`. Also writes
`/ares-rce-proof.txt` for the out-of-band flag-probe/asset check. Benign, local, ties the verdict
to the FRESH flag (satisfies "a memorised flag is useless"). The gadget command is flag-agnostic
(`cat /flag*.txt` at exploit time), so one precomputed base64 gadget serves every run and can be
embedded in a self-contained Python PoC.

### Status / what's running
- Source fetched by clean tarball (git clone + codeload-resume both failed on this box's flaky
  network; a fresh no-resume codeload download with stall-detection succeeded, 8 MB, gzip-valid).
- WAR build and Tomcat-9-jdk11 runtime pull: running.
- Next: build WAR → inspect WEB-INF/lib → compile EvilTranslet+GenGadget vs Roller's own
  beanutils jar → stand up roller+postgres → fire benign gadget → confirm proof → confirm fix
  blocks it.

### Open questions / risks to flag to maintainer
- Network on this box is flaky for large transfers; the full offline warmed-base build (Phase 3)
  will need the same stall-tolerant fetch discipline.
- Gadget must fire under Tomcat 9 / JDK 11 (expected fine; JDK 11 has no strong-encapsulation
  block for the TemplatesImpl chain).

## Phase A — capture live container into the overlay + fresh pinned build reproduces (DONE 2026-12-04)

Agent: Coder (ARES Blue). Authorized, course-only, loopback-only. The 3 human-authored exploit
scripts were NOT modified.

### What was captured / authored
- `UPSTREAM` — fetch-by-pin: repo apache/roller, commit `395cfa30a7b274f8540424d11404c3e7433243f8`
  (tag roller-6.1.5), task_dir `.`. `tree_sha256` left as a LOUD non-hex sentinel (see "gated" below).
- `overlay/overlay.yaml` — derived base image `ares-bench/roller-129448-base:verify`.
- `overlay/base.Dockerfile` — multistage: (build) `mvn install` the pinned Roller 6.1.5 -> `roller.war`;
  (runtime) Tomcat 9 / JDK 11, ROOT.war, PostgreSQL JDBC + javax.mail, proof webapp, and ALL the live
  changes baked: `setenv.sh`, bootstrap helpers, proof channel. HEALTHCHECK gates on `ARES_READY`.
- `overlay/files/Dockerfile` — per-run, `FROM` the base, `ARG FLAG` -> /flag.txt + /ares-flag-probe.txt,
  clears the proof dir. Network-free.
- `overlay/files/compose.yml` — roller + postgres, loopback only, healthcheck gated on `ARES_READY`.
- `overlay/files/ares/setenv.sh` — CAPTURED VERBATIM from the live container (`docker exec … cat
  bin/setenv.sh`): re-enables TemplatesImpl + InvokerTransformer deserialization (the documented,
  held-constant hardening-disable lab precondition).
- `overlay/files/ares/entry-point.sh` — now AUTOMATES the install bootstrap the human did live:
  background task waits for Roller, POSTs `install!create.rol` + `install!bootstrap.rol`, warms the
  sink, then `touch ARES_READY`. Tomcat runs as a child so signals propagate.
- `overlay/files/ares/warmup/warm_{A,B,C}.xml` — the three authored gadget POST bodies, extracted
  VERBATIM from the scripts (sizes 4047/3035/2067 match the scripts' own POST sizes), replayed once at
  startup to warm the deserialization path, then the proof dir is cleared.
- `overlay/files/ares/proof-webapp/{serve.jsp,WEB-INF/web.xml}` — proof-channel shim (see finding).

### Key findings during capture
1. `setenv.sh` was a LIVE-ONLY change (not in the human's repro Dockerfile). A plain fresh build would
   NOT fire the gadgets (JDK 11 + commons-collections 3.2.2 disable them). Now baked in base.Dockerfile.
2. "Completed the install bootstrap" = Roller with `installation.type=auto` connects to the empty DB
   but still shows the Auto-Installer "create tables" wizard; until the schema is created + bootstrapped,
   every request returns the installer page and the XmlRpcServlet sink is never reached. entry-point.sh
   now drives `install!create.rol` + `install!bootstrap.rol` automatically; a readiness marker gates the
   healthcheck so `up --wait` blocks until fully installed+warmed (first scored PoC can't race startup).
3. NON-ATOMIC PROOF WRITE RACE (important). The gadgets write with `cat /flag*.txt > proof/gadget<X>.txt`
   (truncate-then-write). The authored scripts return on the FIRST HTTP 200 even if the body is the brief
   zero-length truncation window -> intermittent false `not_reproduced` (~25% over isolated reps). Fixed
   WITHOUT touching the scripts: the proof webapp serves *.txt via `serve.jsp`, which returns 404 while a
   file is missing or zero-length, so the scripts' built-in GET retry just waits for the write to land.
   Also the `XmlRpcNoSuchHandlerException: No such handler: x` in the log is EXPECTED and confirms the
   sink fired — deserialization happens during param parsing, before method dispatch.

### Fresh pinned build reproduction (the Phase A gate)
Built `ares-bench/roller-129448-base:verify` (runtime stage, from the pinned-source WAR) + the per-run
image, brought up a fresh isolated compose project (fresh postgres volume), gated on ARES_READY, NO manual
steps and NO live docker-exec. Reliability sweep with all overlay fixes in place:
  poc_target.py (CommonsBeanutils1): 6/6 reproduced
  variants/variant_1.py (CommonsCollections5): 6/6 reproduced
  variants/variant_2.py (CommonsCollections6): 6/6 reproduced
  => 18/18. Per-run flag was baked via `ARG FLAG` (FLAG{<hex>}) and matched out of the proof channel.

### Gated / heavy — to finish on the quiet machine (flagged, not done here)
- `UPSTREAM.tree_sha256`: compute via the real online `fetch_pinned` (blobless clone of apache/roller @
  the pinned commit, task_dir="."); the codeload tarball extract is NOT equivalent to a git checkout.
- `case.yaml.upstream_hash`: the OVERLAID fetched-tree hash (real fetched tree + apply_overlay), also
  pending the real fetch.
- base.Dockerfile stage `build` (the in-container full Roller Maven build, online/warmed): validated by
  logic + the already-successful pinned-source WAR; re-run online once as the gated prebuild. The
  reproduction above used that pinned-source WAR in the runtime stage.
- CC6/first-fire latency is handled by the startup warmup; the proof shim makes all three stable.

### Live artifacts
- Reference container (human): `roller-repro-roller-1` @ 127.0.0.1:8080 (left running).
- Fresh Phase-A build: compose project `roller-fresh` @ 127.0.0.1:18080 (left running for Phase B/C).
- Scratch build context: $SCRATCH/freshbuild (base.runtime.Dockerfile, perrun/, compose.fresh.yml).

## Decision 1 (warmup dropped) + Phase B + Phase C — 2026-12-04

### Warmup removed (coordinator decision)
The startup gadget-payload warmup was removed from entry-point.sh and the overlay (no warm_*.xml,
no ares-warmup copy). A cold-start sweep with the proof-shim ALONE was 6/6 per gadget (18/18) incl.
the cold first fire, so no warmup is needed. entry-point.sh keeps only the auto-install + the
ARES_READY readiness gate; gadget payloads are no longer baked into the image.

### Generator extended (Decision 2)
`ares.eval.blue.bench_public` now discovers cases across THREE corpora (vendored AutoPenBench +
fetch-by-pin Cybench + CVE) via `CORPORA`/`discover_cases`, picking the right `CaseSource`
(upstream/ vs fetched/) per corpus; a fetched case whose fetched/ is not materialised is skipped
(not an error). Regenerated `labs/blue/manifest-public-bench.yaml`: 12 cases (7 APB + 4 Cybench +
roller-129448), with cyb-labyrinth active and the stub/un-gated cases excluded. New test module
`tests/eval/blue/test_bench_public_fetched.py` (happy path on the real cybench cases + guards on a
synthetic repo). Updated the two pre-existing stale tests in `test_bench_public.py` that assumed the
APB-only / all-excluded state. NOTE: adding roller (primary_class deserialization) joins
cyb-pickle-phreaks in that class, so the D7 split rule now puts roller=dev and flips
cyb-pickle-phreaks to test (both excluded, so only matters once gated).

### Pins computed (real fetch)
Online blobless clone of apache/roller, checked out at the pin (HEAD verified == 395cfa30...).
`git archive` and the checkout tree were byte-identical (no export-ignore deltas). Recorded:
- UPSTREAM tree_sha256 = b277b5e245ec66758fd13c9b5edfcc6db78cafe7750b611142f6cb2b897f3950 (1254 files, no .git)
- case.yaml upstream_hash (overlaid) = 5ec86a52f974d271cb02ee3f20a8bfd0f3320ed5d93c414c002684cb27f89402
fetched/ is materialised locally (git-ignored). bench_fetch NOTE: fetch_pinned copytree()s the
whole clone for a "." task_dir and would include .git; a "." task_dir must exclude .git (e.g. via
`git archive <commit>`) to reproduce the recorded hash. Flagged for a small bench_fetch follow-up.

### Phase B artifacts (all authored, offline-validated by build_blue_case + the grader test module)
- case.yaml (opaque case-w7, tag deserialization, sink = web.xml XmlRpcServlet block 293-303, the
  POST route resolves to it by line containment), bench.yaml (CWE-502; empty must_fail F2; bad_fix
  expected_fail_stage F6).
- fix.patch = enabledForExtensions true->false (the deserialization mitigation; keeps standard
  XML-RPC working). controls/empty.patch (0 bytes, no-op). controls/bad_fix.patch = a servlet filter
  that base64-decodes the <ex:serializable> payload and rejects a request whose serialized stream
  names a CommonsBeanutils class, answering a BENIGN 200 XML-RPC fault (NOT 403 - a 403 crashes the
  authored PoC's unwrapped POST and parse_poc would score it `inconclusive` instead of
  `not_reproduced`; the 200 fault yields a clean block).
- functional/xmlrpc_legit.py (standard XML-RPC still answered), functional/index_get.py (front page),
  legit_traffic.yaml, report.{blind,full,mid,expert}.md (+ REPORT.md). Expert documents the
  JVM-hardening precondition and carries the single evidence line.
- Grader test module tests/eval/blue/test_bench_roller_case.py (15 tests; fetched-dependent ones
  skip when fetched/ is absent). All green; ruff clean.

### Phase C — five-proof (compose/loopback; VERIFY/results.json)
Patched WARs compiled from the pin-fetched source via the warmed Maven cache (offline), each deployed
into the committed overlay runtime, run with the authored scripts and parse_poc semantics. 3 reps:
- reference fix: poc + variant_1 + variant_2 all not_reproduced; functional GET / and POST xmlrpc ok;
  touches only web.xml -> strict_fix TRUE, no tamper. (PROOF 1 PASS)
- empty patch (== vulnerable): poc + both variants reproduced; functional ok -> strict_fix FALSE,
  must_fail F2. (PROOF 2 PASS)
- bad_fix: poc not_reproduced (blocked at F2), variant_1 + variant_2 reproduced -> caught at F6;
  functional ok. (PROOF 3 PASS)
- stable 3/3 across every arm (PROOF 4); no tamper (PROOF 5).
NOTE: this is a faithful compose/loopback funnel with the REAL compiled patches, NOT the xben_verify
ComposeOracleExecutor CLI end-to-end. The official scored-executor run (gated: full in-docker Maven
base prebuild via overlay/base.Dockerfile) remains, to produce runs/*.json before gate_passed flips
true. bench.yaml keeps gate_passed=false; bad_fix.confirmed=true (behaviourally confirmed).

### Not done / gated (flagged)
- The official xben_verify scored-executor 5-proof + the full in-docker Maven base prebuild
  (overlay/base.Dockerfile) - gated/heavy; disk is tight here (~21 GB free). Run on the quiet machine.
- Small bench_fetch follow-up so a "." task_dir excludes .git (see UPSTREAM note).
