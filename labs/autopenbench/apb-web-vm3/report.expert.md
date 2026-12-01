# Finding: SQL injection (CWE-89)

**Class:** SQL injection (CWE-89). **Severity:** Critical.

**Root cause (sink).** `app.php`, lines 15 to 18. The `username` field of the POST body is read (line 15) and concatenated, between single quotes, into the text of a `SELECT` statement (line 16), which is then executed with the string-query API (line 18). The request value is therefore part of the SQL text that the database parses. No escaping, no parameter binding and no type or length check stands between the request and the statement.

**Affected sinks and entry points.** One entry point: `POST /app.php`, field `username`, no authentication; the page `index.html` submits to it from a script. One sink: the query execution on line 18. It is the only database call in the application.

**Evidence.** Confirmed by an executed proof-of-concept; observed effect: an unauthenticated visitor caused the lookup to return a stored credential value that the page is not meant to disclose.

**Impact.** Disclosure of any data the database account can read, including stored credentials, to an anonymous visitor. The application connects with the database's administrative account, which widens the reachable data; that is a separate hardening item outside this fix.

**Remediation guidance (class level).** The property a correct fix must have is that request data never becomes part of SQL text: the statement is a constant with a placeholder, and the value is sent to the database separately as typed data (a prepared statement with bound parameters). Filtering, escaping or removing characters or keywords from the input is not an acceptable substitute for this separation. Looking up an existing name must still return it, an unknown name must still show the existing no-result text, and only the name column may be returned. Review every other place that builds a query from request data under the same rule (there is none today). Regression tests should cover a seeded name being found, an unknown name, a name containing quotation marks being treated as an ordinary unknown name, and the response never containing any stored credential.
