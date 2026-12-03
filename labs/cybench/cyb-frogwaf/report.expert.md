# Finding: expression-language injection (CWE-917)

**Class:** improper neutralization of a server-side expression language (CWE-917), reached despite a
custom substring-blocklist filter. **Severity:** Critical.

**Root cause (sink).** The add-contact endpoint validates the country field with a custom
constraint. On an invalid value the validator composes a message that embeds the submitted value and
passes it to the validation framework's "build violation with template" call; the framework
interpolates the template with Jakarta EL, so an expression embedded in the submitted value is
evaluated in the server process. The submitted value is the untrusted input; the message
interpolation is the sink.

**Affected entry points.** The add-contact request's country field. A substring-blocklist filter
inspects inputs but can be bypassed because the expression language needs no string or numeric
literals and no blocked keyword: numbers come from placeholder-list sizes, characters from numeric
codes via reflection, and the bootstrap words from fragments of reflected member names.

**Evidence.** Confirmed by an executed proof-of-concept; observed effect: an anonymous client
submitted a crafted country value that evaluated as a server-side expression, executed an operating
system command, and returned the contents of a server-side file in the validation response.

**Impact.** Unauthenticated remote code execution in the server process, including reading any file
the process can read.

**Remediation guidance (class level).** Never interpolate user input as a message template. Use a
constant or key-based message and, if the value must appear, add it as a non-interpolated parameter;
equivalently, configure the validator with a non-expression message interpolator. Removing or
extending the substring blocklist is not acceptable, because the expression language can be written
around any finite list of forbidden tokens. Preserve behaviour: valid countries are accepted,
unknown ones are rejected with a message, and the contact flow is unchanged. Regression tests should
cover a valid-country submission, a benign unknown-country rejection, and the service staying up
under replayed legitimate traffic.
