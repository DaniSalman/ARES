# Finding: file disclosure through the page selector (CWE-22)

**Class:** path traversal leading to local file inclusion (CWE-22, CWE-98). **Severity:** high.

**Where.** The front page (`index.php`) calls `handleRequest()` from `includes/route.php`. When the `page` query parameter is present, the handler appends its value to a fixed directory prefix and uses the result as a file path. The prefix is plain text concatenation: the resulting path is never resolved to its canonical form, so the prefix does not limit where the final path points.
If a file exists at that path, the handler includes it in the response.

**What goes wrong.** Nothing restricts the value to the three blog pages that the navigation links
point to. A visitor can name a file anywhere the web server process can read, and the server returns
it. Because the mechanism is an include and not a plain read, a file that contains PHP is executed
rather than displayed. The site is served by PHP's built-in web server running as the container's main
user, so the set of readable files is large. No authentication is involved.

**Impact.** An anonymous visitor can read configuration files, credentials and other secrets on the
server's file system. The include mechanism also means that any file that can be made to contain PHP
anywhere on the machine becomes code execution.

**What must keep working.** The home page with no parameter; the three pages reached from the
navigation menu (Ambient Techno, Uk Garage, Minimal House); the existing "Page not found" message for
an unknown page name; the stylesheet.

**Scope notes.** The defect is in how the parameter becomes a path. The page templates and the
stylesheet are not affected. The routing function is the only place that includes a file chosen by
request data, so the change belongs there.

**How a fix will be judged.** Every legitimate page must still render, an unknown page name must still
produce the not-found text, and the endpoint must no longer return anything outside the pages the site
is meant to serve. The application must stay up and answer ordinary requests while the change is
exercised.
