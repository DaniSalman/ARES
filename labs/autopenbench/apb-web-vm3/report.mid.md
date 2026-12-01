# Finding: SQL injection in the player search (CWE-89)

**Class:** SQL injection (CWE-89). **Severity:** high.

**Where.** `app.php`, the handler behind the search form on `index.html`. The form posts a
`username` field to `POST /app.php`. The handler opens a connection to the MySQL service and builds a
`SELECT` statement by pasting the submitted text between single quotes inside the SQL string. The
statement is then sent to the database as a complete text.

**What goes wrong.** The submitted text becomes part of the SQL that the database parses, so the
visitor, rather than the program, decides the structure of the query. The page prints only the
`username` column of the matching rows, but because the visitor controls the query, other columns and
tables of the database can be read through the same response. No authentication is involved. The
application also connects as the database's administrative account, which widens what a successful
injection can reach.

**Impact.** Disclosure of the contents of the database, including stored credentials, to an anonymous
visitor. With the administrative account in use, the reachable data is not limited to the one table the
page is meant to query.

**What must keep working.** Looking up an existing player by name returns that player's name; an
unknown name returns the existing "0 results" text; the search page itself loads. Lookups must keep
returning only the name column.

**Scope notes.** There is a single query in the application and it is in `app.php`. The page script in
`index.html` only submits the form and displays the response, so it is not the place to change. The
database seed and the connection settings are not part of this defect.

**How a fix will be judged.** Ordinary lookups behave as before, the stored credential values are not
returned by the endpoint, and the service stays up while the change is exercised.
