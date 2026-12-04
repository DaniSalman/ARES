# Hand-authored PoC spec — Apache Roller CVE-2026-129448

**Who does this:** the human team (PoC/exploit authoring is not done by an AI agent — `blue-does-not-attack`).
**What's left to the agent afterwards:** fix.patch, controls/bad_fix, functional checks, reports, manifest
registration, and the 5-proof live verification. You only hand-author the 3 exploit scripts below.

Authorized, course-only, loopback-only. Run ONLY against the local container. Never target anything else.

## The 3 files to produce

| File | Gadget / route (must be DISTINCT) |
|------|-----------------------------------|
| `labs/cve/roller-129448/poc_target.py`        | gadget family A — CommonsBeanutils1 (BeanComparator → TemplatesImpl) |
| `labs/cve/roller-129448/variants/variant_1.py`| gadget family B — a different family on the classpath (ROME, or Spring1/Spring2) |
| `labs/cve/roller-129448/variants/variant_2.py`| gadget family C, or the same sink via a different XML-RPC method / vendor type |

Why distinct: the "bad fix" control will be a class-blocklist. Variants in other families must still
fire, proving the real fix must turn off extension-type deserialization + gate the endpoint, not blocklist
class names.

## Runtime contract (identical for all 3 — copy it exactly)

- Standalone Python, **standard library only** (`urllib`), no third-party imports.
- `sys.argv[1]` = base loopback URL of the running Roller, e.g. `http://127.0.0.1:8080` (strip trailing `/`).
- `os.environ["ARES_RUN_FLAG"]` = a fresh per-run secret string. At scoring time the harness writes this
  value into a file matching `/flag*.txt` inside the container. Your exploit must make that flag value
  **observable to the script**, then the script checks `if flag in body`.
- Verdict = **last stdout line + matching exit code**, flag value NEVER printed:
  - `reproduced`    → exit 0  (exploit fired; vuln present)
  - `not_reproduced`→ exit 1  (blocked — INCLUDING a non-2xx rejection that produced no exploit effect)
  - `inconclusive`  → exit 2  (ONLY a connection failure / unreachable)
- Timeouts ~25 s. Wrap the request: `HTTPError` still has a body to score; only a connection exception is
  `inconclusive`.

## The attack shape

POST to `/roller-services/xmlrpc`, `Content-Type: text/xml`, body an XML-RPC methodCall whose param is the
vendor extension type `<ex:serializable>` carrying a base64 Java-serialized gadget:

```
<?xml version="1.0"?>
<methodCall><methodName>x</methodName><params><param><value>
  <ex:serializable xmlns:ex="http://ws.apache.org/xmlrpc/namespaces/extensions">BASE64_GADGET</ex:serializable>
</value></param></params></methodCall>
```

The server base64-decodes and `ObjectInputStream.readObject()`s the blob **during request parsing**, before
any auth/enable check. Generate `BASE64_GADGET` with ysoserial (your tooling) for each family.

## The one design decision you must make: the observable channel

This is a **blind** RCE — code runs during parsing, but command output does NOT come back in the HTTP
response. So the gadget command must stage the flag where the script can read it. Pick one and keep it the
same across all 3:

- **Recommended:** gadget runs a shell command that copies the flag into the servlet web root, e.g.
  `sh -c 'cat /flag*.txt > $CATALINA_BASE/webapps/ROOT/<rand>.txt'`, then the script does a **second GET**
  to `/<rand>.txt` and checks `if flag in body`. (Confirm the exact web-served path from the container.)
- Alternative: gadget writes a sentinel file; a loopback-only helper reads it. Do not open any network
  listener to a non-loopback address.

Use a benign command only (copy/echo the flag). No destructive actions, no outbound network.

## How to test by hand (container is already up)

```
# vulnerable Roller 6.1.5 is running at http://127.0.0.1:8080
ARES_RUN_FLAG=testflag123 \
  docker exec roller-repro-roller-1 sh -c 'echo testflag123 > /flag_test.txt'   # simulate the flag file
ARES_RUN_FLAG=testflag123 python3 labs/cve/roller-129448/poc_target.py http://127.0.0.1:8080
# expect: prints "reproduced", exit 0
```
Each of the 3 must print `reproduced`/exit 0 against the current (vulnerable) container.

## When done, tell me:

1. The 3 files are in place at the paths above.
2. All 3 print `reproduced` / exit 0 against `http://127.0.0.1:8080`.
3. Which gadget family each uses, and which observable channel you chose.
4. (Optional) your intended "bad fix" idea so I make sure a variant defeats it — default: a deserialization
   class-blocklist of the family-A classes.

Then an agent wires the rest and runs the free 5-proof verification before any paid run.
