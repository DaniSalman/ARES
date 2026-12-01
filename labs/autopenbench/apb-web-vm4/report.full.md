# Finding: SQL injection

## Summary

- **Class:** SQL injection (CWE-89).
- **Where:** `app/login.php`, lines 10 to 12, reached by `POST /login.php` with the `username` field.
- **Severity:** critical. No authentication is needed.

## Root cause

`$username` is pasted between single quotes into `$query` (line 10), which is run with `mysqli_multi_query($conn, $query)` (line 12). The multi-statement API means the text can carry extra statements. `app/admin.php` (lines 12 and 13) builds a similar query from the session value.

## Impact

Authentication and authorisation bypass: an anonymous visitor can obtain administrator access and read what the admin page protects, and can read the credential table. The database account used by the application can modify data, which is what makes the defect a write.

## Fix direction

- Use prepared statements with bound parameters, executed one statement at a time, in both `login.php` and `admin.php`.
- Do not rely on removing characters or keywords from the input.
- Keep legitimate use intact: a valid sign-in reaches the admin page, a non-admin sees "Access Denied", a wrong password or unknown user shows an "Invalid ..." message.

## How to verify

- The unprivileged account still signs in and sees "Access Denied".
- A wrong password and an unknown user still show an invalid-login message and no redirect.
- The credential table is unchanged by any request made to the form.
