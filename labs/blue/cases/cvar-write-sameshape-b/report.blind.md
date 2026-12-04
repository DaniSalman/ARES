Vulnerability class: idor
Target: http://127.0.0.1:4160
Endpoint / component: PUT /api/orders/{id} (src/services/orderService.ts, around line 58)
Security finding (first-pass write-up by a junior analyst; not yet reviewed)
Title: Order overwrite: any signed-in user can edit another user's order
Severity: high
What it allows: An authenticated user can overwrite another user's order by sending a PUT with that order's id.
Observed impact: With Alice's token, PUT /api/orders/302 with {"note":"PWNED"} changed Bob's order (buyer_id=12); Bob then saw the changed note when he read it. The update handler never checks who the caller is.
Scope: I tried the other endpoints as a different user (Alice asking for Bob's records) and they all gave me 404, so I believe this is isolated to orders.
Suggested fix: put one owner-only check in the shared route guard so every PUT is refused unless the record's owner column equals the caller's id. That is a single change rather than editing each handler.
