# Finding: uncontrolled file path in the page loader (CWE-22 / CWE-98)

**Class:** Improper limitation of a pathname to a restricted directory (CWE-22), leading to local file
inclusion (CWE-98) and, for files that contain PHP, code execution. **Severity:** High.

**Root cause (sink).** `includes/route.php`, function `handleRequest()`, lines 10 to 14. The value of the `page` query parameter is passed through `no_path_traversal_filter()`, which removes one specific substring from the text (line 11). Its result replaces the path variable that line 10 had just built from the directory prefix, so the prefix is discarded. The handler then tests that a file exists at that path and includes it (lines 13 and 14). The control is a text filter on the request value, not a check on the final location, so values that resolve outside the page directory are not prevented.
The only intended inputs are the three page files linked from the navigation; nothing in the code
enforces that set.

**Affected sinks and entry points.** One entry point: `GET /index.php` with the `page` query parameter,
which needs no authentication. One sink: the include in `handleRequest()` (lines 10, 11, 13 and 14 of
`includes/route.php`), reached only through that function. No other request value reaches a file-system
call. The home page without the parameter and the static stylesheet are not part of the defect.

**Evidence.** Confirmed by an executed proof-of-concept; observed effect: an unauthenticated visitor caused a file outside the intended page set, readable by the application process, to be returned in the HTTP response.

**Impact.** Disclosure of any file readable by the web server process (configuration, credentials,
secrets). Because the file is included rather than read, a file that contains PHP is executed, which can
turn a file-write weakness elsewhere into code execution.

**Remediation guidance (class level).** A correct fix makes it impossible for request data to select a
file outside the directory of pages the site serves. Acceptable properties: the page value is mapped to
a file only through a fixed set of known page identifiers, or the final path is resolved to its
canonical form and verified to lie inside the page directory before use, with failure treated as "not
found". Whatever the mechanism, the check must apply to the path that is actually opened, not to the
request text. The three navigation pages must still render, the home page must still load, and an
unknown page name must still produce the existing not-found text. Review any other include, require or
file-read call that uses request-derived text under the same rule. Regression tests should cover each
legitimate page, an unknown page name, and a value that names a location outside the page directory
being refused.
