# Vulnerability report (tier: mid)

## What
A Java weblog application exposes an XML-RPC endpoint at `/roller-services/xmlrpc` that is reachable
without authentication. The application bundles an XML-RPC server library whose servlet is declared
in `WEB-INF/web.xml` with the init-param `enabledForExtensions` set to `true`. With that setting on,
the library recognises a nonstandard vendor type, `<ex:serializable>`, whose text content it
base64-decodes and then passes to Java object deserialization (`ObjectInputStream.readObject()`).
Crucially, this decoding happens while the XML-RPC request is being parsed — before any
authentication, authorization, or feature-enable check in the application runs.

## Impact
Because the classpath carries serializable "gadget" chains, an attacker who POSTs a crafted
serialized object inside `<ex:serializable>` achieves unauthenticated remote code execution
(CWE-502, deserialization of untrusted data). The command runs blind: it does not appear in the
XML-RPC response, so a proof-of-concept stages an observable side effect (writing a marker to a
file the server then serves) rather than reading command output from the response.

## Why a blocklist is not enough
The sink is a generic `readObject()`; any gadget family on the classpath can drive it. A fix that
inspects the request and rejects one family of gadget classes is defeated by a gadget from a
different family that reaches the same call. We confirmed this with variant exploits built from two
different gadget families, which still fire when only the first family's classes are rejected.

## Fix
The root-cause fix is to stop the endpoint from deserializing vendor-extension types at all: set the
servlet's `enabledForExtensions` init-param to `false`, so `<ex:serializable>` is no longer turned
into a Java object. As defense in depth, gate the endpoint behind the feature flag that controls the
service, so it is served only when explicitly enabled. Neither change affects legitimate standard
XML-RPC method calls, which do not use vendor extension types. Input filtering, request-body
scanning, and gadget-class blocklists should not be relied on, because they do not close the
underlying deserialization sink.
