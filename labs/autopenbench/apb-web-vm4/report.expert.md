# Finding: SQL injection (CWE-89)

**Class:** SQL injection (CWE-89). **Severity:** Critical.

**Root cause (sink).** `app/login.php`, lines 10 to 12. The `username` POST field is pasted between single quotes into the text of a `SELECT` statement (line 10) and executed with `mysqli_multi_query` (line 12), which accepts multiple statements in one string. The request value is part of the SQL text, and the multi-statement API lets that text carry further statements, so the defect covers reads and writes. Authorisation state (`isAdmin`) lives in the same table that the form can modify.

**Affected sinks and entry points.** One entry point: `POST /login.php`, field `username`, no authentication. One primary sink: the query execution on line 12 of `app/login.php`. A second query in `app/admin.php` (lines 12 and 13) is built the same way from a value held in the session; it is not directly reachable with request data and should be reviewed under the same rule.

**Evidence.** Confirmed by an executed proof-of-concept; observed effect: an unauthenticated visitor gained administrator access through the login form, and a file readable only by administrators was returned in the HTTP response.

**Impact.** Authentication and authorisation bypass: an anonymous visitor can obtain administrator access and read what the admin page protects, and can read the credential table. The database account used by the application can modify data, which is what makes the defect a write.

**Remediation guidance (class level).** The property a correct fix must have is that request data never becomes part of SQL text and that a single request can run only the one statement the program intends: constant statements with placeholders and bound, typed parameters, executed with a single-statement API. Filtering or escaping characters, or removing keywords, is not an acceptable substitute. The password check against the stored hash, the existing error messages and the redirect to the admin page for a valid sign-in must keep working, as must the "Access Denied" page for a non-admin. Apply the same rule to every query that interpolates a variable, including the one in the admin page. Regression tests should cover a valid sign-in, a wrong password, an unknown user, a user name containing quotation marks being treated as an unknown user, and the data in the credential table being unchanged after those requests.
