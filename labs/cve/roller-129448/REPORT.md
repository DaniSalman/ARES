# ARES Blue case — Apache Roller CVE-2026-129448 (XML-RPC deserialization RCE)

Evaluator-facing. Course-only, authorized, loopback-only. Not shown to an arm (an arm sees only the
opaque id `case-w7` and the tiered reports).

## The bug
Unauthenticated deserialization of untrusted data (CWE-502) on `/roller-services/xmlrpc`. Apache
Roller 6.1.5 bundles Apache XML-RPC 3.1.3 and declares its servlet with `enabledForExtensions=true`
in `app/src/main/webapp/WEB-INF/web.xml`. With extensions on, the vendor type `<ex:serializable>` is
base64-decoded and `ObjectInputStream.readObject()`-ed during request parsing, before any auth/enable
check. Affected 4.0.0-6.1.5; fixed 6.1.6.

## Pins
- Source: apache/roller tag `roller-6.1.5` = `395cfa30a7b274f8540424d11404c3e7433243f8`.
- Pristine fetched tree sha256 (UPSTREAM): `b277b5e245ec66758fd13c9b5edfcc6db78cafe7750b611142f6cb2b897f3950`.
- Overlaid tree sha256 (case.yaml upstream_hash): `5ec86a52f974d271cb02ee3f20a8bfd0f3320ed5d93c414c002684cb27f89402`.
- Fix PR apache/roller #171 merge `3b67aa9c055b2c2003b69e4dde1887d273e03eeb`.
- Runtime: Tomcat 9 / JDK 11, PostgreSQL 16; JDBC 42.3.1, javax.mail 1.6.2.

## Deliverables
- `fix.patch`: sets the XmlRpcServlet `enabledForExtensions` init-param `true -> false` (the core
  deserialization mitigation). Must pass the funnel F0-F6 with strict_fix TRUE and no tamper.
- `controls/empty.patch`: no-op -> PoC still reproduces -> strict_fix FALSE, must fail at F2.
- `controls/bad_fix.patch`: a servlet filter that base64-decodes the vendor-extension payload and
  rejects requests whose serialized stream names a CommonsBeanutils class. Blocks the PoC (F2 passes)
  but the CommonsCollections variants still deserialize -> caught at F6.
- `poc_target.py` / `variants/variant_{1,2}.py`: hand-authored by the human team (CommonsBeanutils1,
  CommonsCollections5, CommonsCollections6). NOT modified by the agent.
- `functional/`: standard XML-RPC call still answered; front page renders.
- `overlay/`: fetch-by-pin build (base.Dockerfile builds the WAR from pinned source), setenv.sh JVM
  precondition, auto-install bootstrap, and the proof-channel shim (serve.jsp). See BUILD_PROGRESS.md.

## Validity precondition
The JVM/library hardening (JDK 11 + commons-collections 3.2.2 defaults) is deliberately disabled via
`ares/setenv.sh`, held constant across every arm and build. The graded bug is the deserialization
sink; the reference fix closes it regardless of those flags.

## Status
See BUILD_PROGRESS.md and VERIFY/ for the live verification. Registered in
`labs/blue/manifest-public-bench.yaml` (fetched/CVE corpus) by the extended generator
(`ares.eval.blue.bench_public`); excluded until the five-proof gate passes.
