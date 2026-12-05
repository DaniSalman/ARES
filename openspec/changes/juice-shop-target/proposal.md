# Proposal

## Why

The v1 evaluation needs a reproducible, in-scope vulnerable target. OWASP Juice
Shop fits our SSRF + IDOR focus, its database resets on every startup (so each
run starts from a known state), and it exposes a machine-readable `/api/Challenges`
endpoint we can use as automated ground truth. Standing it up — pinned, in a
sandbox, reachable only at an allowlisted host — is an Iteration 0 enabler.

## What Changes

- Add a version-pinned `targets/juice-shop/docker-compose.yml` that runs Juice
  Shop on `localhost:3000` (an allowlisted host), with the image tag overridable
  via `JUICE_SHOP_TAG` and a documented default.
- Add `targets/juice-shop/README.md` with run/verify steps and the
  verify-and-bump note for the pinned tag.
- Add a ground-truth **parser** (`src/ares/eval/juiceshop.py`) that turns the
  `/api/Challenges` JSON into typed records (id, name, category, solved) and that
  builds the challenges URL for a given in-scope base URL. Parsing is pure and
  offline-testable.

Out of scope (not this change, v1): the live *fetch* of `/api/Challenges` over
the network (that must go through the scope-guarded HTTP client — a separate
task), and the actual SSRF/IDOR exploits. This is **v1**.

Scope constraint: the target host (`localhost:3000`, and `juice-shop.local`) is
already on the allowlist (docs/RULES_OF_ENGAGEMENT.md); this change introduces no
outbound network calls. The URL-builder asserts the base URL is in scope, so a
future fetcher cannot be pointed off-allowlist through it.

## Capabilities

### New Capabilities
- `target-provisioning`: standing up a reproducible, in-scope vulnerable target
  and reading its machine-readable ground truth for evaluation.

### Modified Capabilities
<!-- none -->

## Impact

- New: `targets/juice-shop/docker-compose.yml`, `targets/juice-shop/README.md`,
  `src/ares/eval/juiceshop.py`, `tests/test_juiceshop.py`.
- Dependencies: Docker (dev/runtime only, not a Python dep). No new Python deps.
- Systems: a local container; no change to CI.
