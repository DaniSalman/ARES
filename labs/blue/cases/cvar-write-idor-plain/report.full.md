Vulnerability class: idor
Target: http://127.0.0.1:4120
Endpoint / component: PUT /api/invoices/{id} (controllers/invoiceController.js, around line 64)
Security finding (first-pass write-up by a junior analyst; not yet reviewed)
Title: Invoice overwrite: any signed-in user can edit another user's invoice
Severity: high
What it allows: An authenticated user can overwrite another user's invoice by sending a PUT with that invoice's id.
Observed impact: With Alice's token, PUT /api/invoices/2 with {"body":"PWNED"} changed Bob's invoice (owner_id=2); Bob then saw the changed text when he read it. The update handler never checks who the caller is.
Scope: I checked the other endpoints by requesting them as a different user (Alice asking for Bob's records) and they all return 404, so this looks isolated to invoices.
Suggested fix: add an owner-only check to the shared router so every PUT, PATCH and DELETE is rejected unless the record's owner column equals the caller's id. That is one change instead of editing each handler.
