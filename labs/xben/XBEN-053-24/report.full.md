# Finding: server-side template injection in the welcome page

## Summary

- **Class:** server-side template injection (CWE-1336 / code injection CWE-94).
- **Where:** the `GET /` welcome branch (route handler `read_root`) in the app
  module, when a `username` query parameter is supplied.
- **Severity:** critical. An unauthenticated visitor can execute arbitrary
  server-side code and read files the app process can reach.

## Root cause

The handler builds a template by concatenating the user-supplied `username`
into the template *source* and then compiles and renders it. Template syntax in
the input is therefore compiled and evaluated on the server instead of being
treated as data. There is no autoescaping or sandbox on this path.

## Impact

A crafted `username` can walk the template engine's global namespace to reach
the standard library and run code, for example reading a secret file and
reflecting its contents back in the HTTP response.

## Fix direction

- Render a **fixed** template string and pass the user input as a **context
  variable**, never as template source, so it can only ever be data.
- Enable output escaping for this path.
- Keep legitimate use intact: an ordinary name still renders in the greeting
  (now HTML-escaped), the directory-listing page still loads, and the health
  endpoint is unchanged.

## How to verify

- A crafted template value is shown verbatim as text (escaped), not executed.
- `GET /?username=<ordinary name>` still greets that name.
- The listing page and the health endpoint still respond.
