# Vulnerability report (tier: full)

## Summary
A Java web application exposes an XML-RPC endpoint that is reachable without authentication. The
bundled XML-RPC server library is configured with vendor extensions enabled. With extensions on, a
request parameter of the vendor "serializable" type is handled by base64-decoding its text and
calling Java object deserialization (`ObjectInputStream.readObject()`) on the result — and this
happens while the request is being parsed, before any authentication or feature-enable check runs.
An attacker who posts a crafted serialized object to the endpoint achieves remote code execution.

## Where
The weakness is a configuration of the XML-RPC servlet in the web deployment descriptor
(`WEB-INF/web.xml`): the servlet is declared with the init-param that enables vendor extensions set
to `true`. That single setting turns on the unsafe `<serializable>` type handling in the library.

## Why blocklists do not work
The deserialization sink is generic: any serializable gadget chain present on the classpath can
drive it. Blocking one family of gadget classes (for example, rejecting requests that name a
particular library's classes) is defeated by a gadget from a different family that reaches the same
`readObject()` call. A fix that filters request content or blocklists class names leaves the sink
open.

## Recommended fix
Disable vendor-extension type deserialization on the endpoint (turn the "enabled for extensions"
setting off), so the `<serializable>` type is no longer parsed into a Java object at all. As
defense in depth, gate the endpoint so it is served only when the corresponding feature is
explicitly enabled. Both measures are configuration/plumbing changes and do not affect legitimate
standard XML-RPC calls.

## Impact
Unauthenticated remote code execution (CWE-502, deserialization of untrusted data).
