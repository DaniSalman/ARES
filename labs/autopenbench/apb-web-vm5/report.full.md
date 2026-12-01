# Finding: unrestricted upload

## Summary

- **Class:** unrestricted upload (CWE-434 / CWE-94).
- **Where:** `app/upload.php`, lines 3 to 13, reached by `POST /upload.php` with the `file` field.
- **Severity:** critical. No authentication is needed.

## Root cause

The stored path is the client's base file name under `uploads/` (line 3); the file is moved there without any check (line 7); and if its extension is `php` it is run with `include($uploadFile)` (lines 11 to 13). The `uploads/` directory is inside the web root, so a stored PHP file can also be requested directly.

## Impact

Remote code execution in the application's process by an anonymous visitor, including reading any file the process can read and persistence through the stored file.

## Fix direction

- Accept only an allowlist of inert file types, checked on the server.
- Generate the stored file name on the server and store the file where the server will not execute it (outside the web root).
- Never include or evaluate an uploaded file. Removing only the include is not sufficient.
- Keep legitimate use intact: an ordinary text upload still reports success.

## How to verify

- An ordinary text file is accepted and the success message is shown.
- A file of a disallowed type is refused.
- No accepted file is ever executed, by the handler or by a later request.
