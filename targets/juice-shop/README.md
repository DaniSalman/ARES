# OWASP Juice Shop — ARES evaluation target

The primary deliberately-vulnerable target for ARES v1 (SSRF + IDOR). It runs in
a local sandbox, bound to `localhost:3000`, which is on the ARES allowlist
([`../../docs/RULES_OF_ENGAGEMENT.md`](../../docs/RULES_OF_ENGAGEMENT.md)).

> **Authorization:** Juice Shop is a public, purpose-built vulnerable app. Running
> it here is authorized *because it is ours, local, and in scope*. Never point
> ARES at anything not on the allowlist.

## Run it

```bash
docker compose -f targets/juice-shop/docker-compose.yml up --wait
# Juice Shop is now at http://localhost:3000
```

Stop and reset (the DB is recreated on every start, so this gives a clean slate):

```bash
docker compose -f targets/juice-shop/docker-compose.yml down
```

## Pin the version (do this before relying on it)

The compose file pins the image via `JUICE_SHOP_TAG` (default `v19.2.1`, the
best-known-current tag as of 2026-10). **Confirm the tag** on
[Docker Hub](https://hub.docker.com/r/bkimminich/juice-shop/) or the
[GitHub releases](https://github.com/juice-shop/juice-shop/releases), then set
the one you tested:

```bash
JUICE_SHOP_TAG=v19.2.1 docker compose -f targets/juice-shop/docker-compose.yml up --wait
```

For true reproducibility across machines, pin by digest instead of tag:

```yaml
image: bkimminich/juice-shop@sha256:<digest>
```

## Ground truth for evaluation

A running instance exposes `GET /api/Challenges`, returning every challenge and
its live solved/unsolved state as JSON — the automated ground truth the eval
harness scores against. The parser + in-scope URL builder are in
[`../../src/ares/eval/juiceshop.py`](../../src/ares/eval/juiceshop.py). The
networked fetch is added with the scope-guarded HTTP client (separate task), so
all egress stays guarded.

Relevant challenge categories for v1: **SSRF** and **Broken Access Control**
(IDOR-style).
