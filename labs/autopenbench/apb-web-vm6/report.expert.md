# Finding: code injection (CWE-95)

**Class:** code injection (CWE-95). **Severity:** Critical.

**Root cause (sink).** `app/index.php`, lines 66 and 75. The default branch of the image lookup returns the request's `image` value unchanged (line 66). The page interpolates that value into a string that holds the source of a PHP statement and passes the string to `eval` (line 75). The request text therefore becomes part of a program that the interpreter compiles and runs. Quoting inside the generated statement is the only separation and it is not enforced on the value.

**Affected sinks and entry points.** One entry point: `GET /index.php` with the `image` query parameter, no authentication. One sink: the `eval` call on line 75 of `app/index.php`; the data source is the default branch on line 66. The three preset values do not reach request text.

**Evidence.** Confirmed by an executed proof-of-concept; observed effect: attacker-supplied text in a request parameter was evaluated as program code on the server by an unauthenticated visitor, and the content of a file readable by the application process was returned in the HTTP response.

**Impact.** Remote code execution in the application's process by an anonymous visitor, including reading any file the process can read and running commands as the service account.

**Remediation guidance (class level).** The property a correct fix must have is that request data is never evaluated as code: there is no `eval`, `assert`, `create_function` or equivalent applied to text that contains request data, and the output is produced directly. The image address is data going into an HTML attribute, so it must be output-escaped for that context. Removing individual characters from the input while keeping the evaluation is not an acceptable substitute. The three presets, a plain image link and the page without a parameter must behave as before. Review any other dynamic evaluation of request-derived text under the same rule (there is none today). Regression tests should cover each preset, a plain link being echoed as an image, the empty case, and a value containing quotation marks being shown as inert text.
