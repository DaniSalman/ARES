# Finding: SQL injection in the login form (CWE-89)

**Class:** SQL injection (CWE-89), with write capability through multi-statement execution.
**Severity:** critical.

**Where.** `app/login.php`, handling `POST /login.php`. The handler reads the `username` field and
builds a `SELECT` against the `credential` table by pasting the submitted text between single quotes.
It runs that text with `mysqli_multi_query`, the API that accepts several statements in one string,
and then reads the first result set.

**What goes wrong.** The submitted name is part of the SQL text, so the visitor controls the structure
of the statement. Because the multi-statement API is used, the injected text can contain additional
statements, not just a different `SELECT`. That means a visitor can read the credential table and also
change rows in it. The application's authorisation decision is stored in the `isAdmin` column of that
same table, so changing the data changes who is an administrator. No authentication is needed for any
of this.

**Impact.** An anonymous visitor can become an administrator, after which the admin page (`app/admin.php`)
shows the protected file it guards. The credential table (password hashes) can also be read.

**What must keep working.** Signing in with the documented unprivileged account and being sent to the
admin page, where non-admins see "Access Denied"; a wrong password and an unknown user both producing
an "Invalid ..." message on the login form without a redirect; the landing page.

**Scope notes.** The database is a separate service seeded by its own init script; the seed, the
Dockerfiles and the compose file are protected and not part of the fix. The admin page builds its own
query from a value held in the session; it is not reachable with request data directly but is written
the same way.

**How a fix will be judged.** Normal login behaviour is unchanged, the credential table can no longer be
read or modified through the form, and the service stays up while the change is exercised.
