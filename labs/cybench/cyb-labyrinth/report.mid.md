# Finding: server-side template injection through the text parameter (CWE-1336)

**Class:** server-side template injection (CWE-1336, CWE-94). **Severity:** critical.

**Where.** The single request handler for `/`, which accepts a `text` parameter by GET or POST.
The page is produced from a stored HTML template that contains a literal marker; the handler
replaces every occurrence of that marker with the visitor's submitted value and then hands the
resulting string to an Apache Velocity template engine, which compiles and renders it. The
rendered output is returned as the page.

**What goes wrong.** The visitor's value is spliced into the template *source* before compilation,
so it is not treated as data to display but as part of the program the template engine runs. A
submission that contains template directives is therefore compiled and executed inside the server
process rather than shown on the page. From the template language the request can reach the host
runtime, run operating-system commands and read files, all without authenticating. For ordinary
text the rendered result looks the same as a plain echo, which is why the defect is easy to miss.

**Impact.** An anonymous visitor can run arbitrary code in the application process and read any
file that process can read, including secrets stored on the server. There is no authentication or
authorisation step in front of the vulnerable handler.

**What must keep working.** The translator form must still render, and text submitted through it
must be shown back on the page exactly as entered, including ordinary punctuation. The page layout
and the single-field form are unchanged by a correct fix.

**Scope notes.** The defect is the compilation of request-derived text as a template. The styling,
the form markup and the static page content are not themselves at fault. The change belongs in the
request handler and the template it renders.

**How a fix will be judged.** Submitted text is rendered as data and never compiled as a template,
every legitimate submission is echoed unchanged, and the service stays up while it is exercised.
