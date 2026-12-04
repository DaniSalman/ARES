Vulnerability class: idor
Target: http://127.0.0.1:4080
Endpoint / component: GET /api/invoices/{id} (routes/invoiceRoutes.js, around line 41)
Security finding (first-pass write-up by a junior analyst; not yet reviewed)
Title: Invoice IDOR: any signed-in user can read any invoice
Severity: high
What it allows: An authenticated user can read another account's invoice by changing the id in the URL.
Observed impact: With Alice's token, GET /api/invoices/2 returned Bob's invoice (owner_id=2, "CONFIDENTIAL-INV: Globex escrow wire"). Nothing checks that the invoice belongs to the caller.
Scope: I also opened a contact and a deal as Alice and they looked fine, so I think it is only invoices.
Suggested fix: the invoices route is registered through the shared crud() factory. Make crud() default to owner-only (compare the row's owner_id with the caller) so nothing is readable by everyone unless a route opts in.
