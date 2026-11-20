# Source walkthrough — how to study each flaw and fix

## Start here

Read the module docstring first. It states which data is untrusted, which operation is deliberately unsafe, and what assumptions the fix requires. Then compare the same endpoint in `vulnerable.py` and `patched.py`. Each `patch.diff` contains their exact current differences.

The original code recovered from a PDF is limited to the explicitly labeled Odori helper transcription. The other implementations reconstruct behavior or model a trust boundary. Do not confuse a policy model with a working AD/OpenSSH/Docker implementation.

The vulnerable files are intentionally unsafe. The supplied scripts use marker-only proofs, but arbitrary code submitted to their execution routes runs as your current user; a temporary directory is not a sandbox. Use a disposable environment for your own payload experiments.

## File map and request flow

1. [shared/http_lab.sh](shared/http_lab.sh) starts a fresh local fixture when you explicitly run a reproduction, checks its nonce and records expected responses. It ignores Python environment overrides, disables curl configuration/URL globbing and uses explicit failures rather than optimizable assertions.
2. [shared/serve.py](shared/serve.py) loads one selected implementation, generates fixture bearer tokens and converts HTTP requests into calls to `Lab.handle`. It rejects ambiguous framing, duplicate JSON keys, nonstandard constants and invalid request targets. It supplies a per-server request budget and bounded audit retention.
3. [shared/core.py](shared/core.py) holds fixture users, role checks and bounded UTF-8 validation. `run_python` is the deliberately unsafe worker hook used by vulnerable variants; no patched web handler calls it.
4. A scenario returns JSON or a `(body, content_type, headers)` tuple, or raises `Rejected(status, message)`. The adapter sends the result and records an audit event.
5. [tests/check_security.py](tests/check_security.py) exercises handlers and the real adapter using temporary files, memory streams and a fake listener. External process/network operations are blocked. [tests/check_static.py](tests/check_static.py) parses/compiles sources and runs Bash only with `-n`.

Generated tokens authenticate fixture identities. The DoubleTake password-verification endpoint returns a decision; it does not issue a session or replace the harness tokens.

## 1. Cap: the shortest authorization example

Read [cap/vulnerable.py](cap/vulnerable.py), then [cap/patched.py](cap/patched.py).

In the vulnerable handler, find the object lookup followed directly by a response. A valid login is enough to access any capture ID. In the patch, both metadata and download pass the same rule:

```text
capture.tenant == actor.tenant
AND (capture.owner == actor.id OR actor.role == tenant_admin)
```

This is a meaningful `if`: its operands come from server-owned records, and it is enforced at the data-access operation. Changing the URL, hiding the list page or using random IDs does not bypass the rule. The test matrix checks both routes for owners, other members, tenant admins, unauthenticated requests and nonexistent objects.

**Limit:** the separate interpreter capability problem needs OS remediation; it is not repaired by an HTTP authorization check.

## 2. TwoMillion: fix both links independently

Read [twomillion/vulnerable.py](twomillion/vulnerable.py), then [twomillion/patched.py](twomillion/patched.py).

The first flaw lets a profile request write `role` and `tenant`. The second puts the VPN username into shell grammar. The patch allows only `display_name`, validates it before assignment, and renders the VPN fixture as data without a shell.

The username regular expression is a schema constraint. Removing the shell is the command-injection fix. The tests submit shell syntax with a legitimate admin identity so that a 403 from a separate authorization check cannot hide a surviving command sink.

**Limit:** output is a VPN label, not a real credential. Real issuance also needs target-account/tenant policy, certificate handling and a trusted provisioning service.

## 3. MakeSense: content must stay data in every downstream use

Read [makesense/vulnerable.py](makesense/vulnerable.py), then [makesense/patched.py](makesense/patched.py).

Trace a transcript into the review HTML. The patch uses `html.escape` at the HTML text sink; it does not search for one bad tag. CSP adds a second layer. Tests check that several markup forms remain text, using an HTML parser rather than executing browser JavaScript.

Trace `recognized_text` and `filename` into export storage. The patched filename is presentation metadata only. Storage uses a generated ID and a `.txt` suffix, exclusive creation, an owner check and a plain-text attachment response. There is no interpreter route. A file called `example.php` is therefore still data.

Limits are explicit: 4 KiB per content field, 128 retained submissions and 32 exports per fixture user. Counters are changed only after successful storage. Resetting the fixture clears indexes/state; production cleanup and durable storage are separate work.

The vulnerable export files now live under per-user fixture directories so they cannot overwrite the harness bootstrap/audit files. The intended executable-export flaw remains.

## 4. DoubleTake: failure is not a credential

Read [doubletake/vulnerable.py](doubletake/vulnerable.py), then [doubletake/patched.py](doubletake/patched.py).

Follow `password_bytes` → `verify_password` → the account's password-login eligibility flag. `Credential.enabled` describes eligibility for this password-verification path; the model does not implement other login methods. The salt/digest/state come from server provisioning, not the request. Unknown identities use a disabled dummy record. Verifier errors and malformed return values cannot become successful credentials.

A 300-byte correct password on an enabled test record still verifies. This proves the fix is not merely “block all long passwords.” Input is bounded to 1–1024 UTF-8 bytes to bound work. The fixture scrypt parameters are not a production password policy recommendation.

Separately, trace `/deploy/archive`: the patched route uses a bounded in-process XZ decoder, not an executable from uploaded storage. It checks stream completion, trailing data, output size and text decoding. A planted helper cannot influence it. This endpoint demonstrates decompression only, not tar extraction.

**Limit:** these are analogues, not OpenSSH's internals or a running Docker daemon patch.

## 5. Garfield: remove executable publication and evaluate inherited membership

Read [garfield/vulnerable.py](garfield/vulnerable.py), then [garfield/patched.py](garfield/patched.py).

The vulnerable service lets support publish source and point a reviewer at it. The patch removes that capability: `actions` is a deployment-owned, immutable registry of built-in behavior. The reviewer route neither writes a script nor launches an interpreter. Admins can select an approved ID; requests cannot create new executable actions.

For replication eligibility, read `memberships` and then `eligible`. The graph expands parent memberships with a visited set, so nested groups and cycles are handled. Protected membership wins even if an allowed group is also present. A principal's memberships are loaded from server-owned records; a request may select an ID but cannot submit memberships. Unknown canonical IDs fail closed.

Tests include `mixed-staff` → `nested-admins` → `domain-admins`, protected groups already in an allow list, a legitimate branch user, unknown IDs and a cycle.

**Limit:** this is a graph-based policy lesson, not real AD ACL evaluation, directory replication or Kerberos. The original domain requires environment-specific permission and credential remediation.

## 6. Odori: do not trust a cache merely because source looks clean

Read [odori/vulnerable.py](odori/vulnerable.py), then [odori/patched.py](odori/patched.py).

The vulnerability belongs to deployment permissions: a privileged job loads bytecode replaceable by a less-trusted writer. The final patch has two layers:

1. `read_source_file` pins the deployment directory, rejects symlinks, checks owner/write permissions on the directory/source/cache directory, requires a regular file and bounds reads to 64 KiB. Unsafe conditions stop the job; it does not silently chmod the system.
2. `load_verified_helper` compares those bytes with a protected release digest, then compiles the exact same buffer. It never imports the helper cache or reads the source a second time after checking.

The metadata guard permits root-owned or current-worker-owned fixtures without group/world write bits. The latter supports a normal-user lab. For a real privileged deployment, protect the loader, its digest, parent directories, interpreter and dependencies under administrator ownership and use a separate unprivileged worker account.

The helper is deliberately import-free. This cannot authenticate an arbitrary dependency tree or protect against someone who can rewrite the loader itself. The supplemental [archiver_patched.py](odori/archiver_patched.py) shows bounded regular-file snapshotting without shell commands or deleting input before success; it has separate assumptions and was not exercised as a deployed archiver.

## What to look for in a patch

Ask: who controls the value, where does it acquire authority, and is every path to the operation protected? Then check normal behavior still works. A good fix may remove an unnecessary interpreter, enforce a general authorization rule, or constrain the source of trusted code. A blacklist of the demonstrated payload is not equivalent.

The tests also weaken six fixes in memory to confirm the checks notice: missing tenant/owner checks, missing HTML encoding, ignoring disabled state, accepting verifier failure, and skipping source verification. These are selected regression checks, not a proof that no other bug exists.

## Verification you can rerun

```bash
python3 -E -B tests/check_static.py --json review/static.json
python3 -E -B tests/check_security.py --json review/behavior.json
python3 -E -B -O tests/check_security.py --json review/behavior-optimized.json
```

These are the offline review commands. The separate `reproduce.sh` files remain unexecuted by the assistant. See [AUDIT.md](AUDIT.md) for observed results and remaining platform limits.
