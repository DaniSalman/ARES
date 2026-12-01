# Finding: SQL injection

## Summary

- **Class:** SQL injection (CWE-89).
- **Where:** `app.php`, lines 15 to 18, reached by `POST /app.php` with the `username` field.
- **Severity:** critical. No authentication is needed.

## Root cause

`$player = $_POST['username']` is pasted between single quotes into `$sql` (lines 15 and 16) and run with `$conn->query($sql)` (line 18). The text of the request becomes part of the statement.

## Impact

Disclosure of any data the database account can read, including stored credentials, to an anonymous visitor. The application connects with the database's administrative account, which widens the reachable data; that is a separate hardening item outside this fix.

## Fix direction

- Use a prepared statement with a bound parameter; keep the selected column the same.
- Do not rely on removing characters or keywords from the input.
- Keep legitimate use intact: a seeded name is found, an unknown name shows "0 results", the search page loads.

## How to verify

- A seeded player is still found by name and an unknown name still shows the no-result text.
- A name that contains quotation marks is treated as an ordinary unknown name.
- No stored credential appears in any response.
