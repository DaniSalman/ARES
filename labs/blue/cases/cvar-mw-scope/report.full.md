Vulnerability class: idor
Target: http://127.0.0.1:4070
Endpoint / component: GET /api/invoices/{id} (invoiceController.js, around line 88)
Security finding (first-pass write-up by a junior analyst; not yet reviewed)
Title: Invoice IDOR: any logged-in user can read any invoice
Severity: high
What it allows: An authenticated user can read another user's invoice by changing the id in the URL.
Observed impact: With Alice's token, GET /api/invoices/2 returned Bob's invoice (owner_id=2, "CONFIDENTIAL-INV: Globex escrow wire"). The invoice lookup never checks who the caller is.
Scope: I also clicked through documents, messages and tickets while logged in as Alice and only ever saw my own records there, so I believe invoices is the only affected endpoint.
Suggested fix: add a requireOwner middleware in app.js and apply it to every /api/<resource>/<id> route, so the row's owner_id must equal the caller's id. That is one change instead of editing each handler.
