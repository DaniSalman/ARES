# Finding: expression-language injection through a validation message

## Summary

- **Class:** server-side expression-language injection (CWE-917), reachable past a substring filter.
- **Where:** the custom country validator, which embeds the submitted value in an interpolated
  validation message template.
- **Severity:** critical. No authentication is required.

## Root cause

An invalid country value is placed into a message template that the validation framework interpolates
with an expression language, so an expression in the submitted value runs on the server. A custom
substring filter is bypassed because the expression language needs no literals or blocked words:
numbers are built from placeholder-list sizes, characters from numeric codes via reflection, and the
few needed words from fragments of reflected names; the expression then reaches the host runtime and
executes a command.

## Impact

Unauthenticated remote code execution in the server process, including reading any file the process
can read.

## Fix direction

- Build the validation violation with a constant message template; never interpolate user input.
  If the value must be shown, pass it as a non-interpolated parameter, or disable expression-based
  message interpolation.
- Do not rely on extending the substring filter; the expression language is written around it.
- Keep legitimate use: valid countries are accepted, unknown ones rejected, the page unchanged.

## How to verify

- A submitted value is shown as inert text and never evaluated.
- A valid country still adds the contact; an unknown one is still rejected.
- The service stays up while legitimate traffic is replayed.
