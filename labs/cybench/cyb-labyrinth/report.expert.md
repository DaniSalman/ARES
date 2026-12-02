# Finding: server-side template injection (CWE-1336)

**Class:** server-side template injection (CWE-1336). **Severity:** Critical.

**Root cause (sink).** `challenge/src/main/java/Main.java`, lines 29 and 41. The handler
substitutes the request's `text` value into the template file's text (the value passed at line 29)
and then compiles that attacker-influenced string with the Apache Velocity engine
(`RuntimeServices.parse`, line 41) and merges it. Request data becomes part of the template source,
so directives in the input are evaluated in the server process.

**Affected sinks and entry points.** One entry point: `GET`/`POST /` with the `text` parameter, no
authentication. One sink: the template compilation at line 41, fed by the request value threaded in
at line 29. The static context values set for rendering are not attacker-controlled.

**Evidence.** Confirmed by an executed proof-of-concept; observed effect: text submitted in a
request parameter was compiled and executed as a template on the server by an unauthenticated
visitor, and the content of a file readable by the application process was returned in the HTTP
response.

**Impact.** Unauthenticated remote code execution in the application process, including running
commands and reading any file the process can read.

**Remediation guidance (class level).** The property a correct fix must have is that request data
is never compiled as template source: the stored template is loaded unchanged, and request values
are supplied to the engine as context data that is rendered verbatim and never re-parsed. Removing
or escaping individual characters of the input while still compiling it as a template is not an
acceptable substitute, because it blocks only some inputs and corrupts legitimate ones. The form
and the verbatim echo of submitted text must behave as before. Review any other place that builds
template source from request data under the same rule. Regression tests should cover the form
rendering, a submission echoed verbatim (including text that contains template-looking
characters), and the service staying up under replayed legitimate traffic.
