# Finding: server-side template injection

## Summary

- **Class:** server-side template injection (CWE-1336).
- **Where:** `challenge/src/main/java/Main.java`, lines 29 and 41, reached by `GET`/`POST /`
  with the `text` parameter.
- **Severity:** critical. No authentication is needed.

## Root cause

The request handler builds the page by substituting the submitted `text` value for every literal
`TEXT` marker in the template file, then compiles the resulting string with an Apache Velocity
template engine (`RuntimeServices.parse`) and merges it. Because the submitted value becomes part
of the template *source*, template directives contained in the value are compiled and executed in
the server process.

## Impact

Unauthenticated remote code execution in the application process: reflection from the template
reaches process execution and arbitrary file reading, so any file the process can read is exposed.

## Fix direction

- Do not place request data into the template source. Read the page template unchanged and pass
  the submitted value to the engine as a context value, rendered as data and never re-parsed.
- Do not rely on removing characters from the input while still compiling it as a template.
- Keep legitimate use intact: the form renders, and submitted text is echoed on the page verbatim.

## How to verify

- The form page still renders and a submission still shows the text back.
- A submission whose text contains template-looking characters is shown as inert text, not
  executed.
