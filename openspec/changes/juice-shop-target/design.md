# Design

## Compose

`targets/juice-shop/docker-compose.yml`:
- `image: bkimminich/juice-shop:${JUICE_SHOP_TAG:-v19.2.1}` — pinned, overridable.
  v19.2.1 is the best-known-current tag as of 2026-10; the README tells the team
  to confirm it on Docker Hub / GitHub releases and bump (ideally pin by digest).
- `ports: "3000:3000"` → reachable at `http://localhost:3000` (allowlisted).
- No volumes → the in-image DB is recreated on each `up`, giving reset-on-start.
- A healthcheck on `/` so `docker compose up --wait` blocks until ready.

## Ground-truth parser (`src/ares/eval/juiceshop.py`)

Pure, offline-testable — no network here (fetching waits for the guarded HTTP
client task):
- `Challenge` dataclass: `id: int, name: str, category: str, solved: bool`.
- `parse_challenges(payload: dict | list) -> list[Challenge]` — accepts the Juice
  Shop `/api/Challenges` shape (`{"status": "success", "data": [...]}` or a bare
  list) and maps each entry, coercing `solved` to bool.
- `challenges_url(base_url: str, guard: ScopeGuard | None) -> str` — appends
  `/api/Challenges`, but first calls the scope guard on `base_url` so an
  out-of-scope base raises `ScopeError`. This keeps a future fetcher in scope by
  construction.

## Key decisions

- **Parse vs. fetch split.** We ship parsing + an in-scope URL builder now; the
  networked fetch lands with the scope-guarded HTTP client so all egress stays
  guarded. This change adds zero outbound calls.
- **Tolerant parsing.** Accept both the wrapped (`data`) and bare-list shapes and
  ignore unknown fields, so a tag bump that adds fields doesn't break parsing.

## Open questions

- None blocking. Exact pinned tag to be confirmed by the team (README notes it).
