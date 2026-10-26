# Spec Delta

## Purpose

How ARES makes outbound HTTP requests: every request is checked against the
authorized allowlist at the transport layer before any connection opens, so no
agent or eval code can reach a host off the allowlist, including via redirects.

## ADDED Requirements

### Requirement: Outbound HTTP is scope-checked before connecting
The HTTP client SHALL resolve each request's target host and reject it via the
allowlist guard BEFORE opening a connection, whenever the host is not on the
allowlist. No connection may be opened for an out-of-scope request.

#### Scenario: Request to an out-of-scope host is blocked before connecting
- **WHEN** code issues an HTTP request to a host not on the allowlist
- **THEN** the client raises a scope error and opens no connection

#### Scenario: Request to an in-scope host proceeds
- **WHEN** code issues an HTTP request to an allowlisted host
- **THEN** the request is sent and its response returned normally

### Requirement: The scope check applies to every request including redirects
The client SHALL apply the scope check to each request it sends, so a redirect
to a different host is re-checked and a redirect cannot escape the allowlist.

#### Scenario: A redirect to an out-of-scope host is blocked
- **WHEN** an in-scope request responds with a redirect to an out-of-scope host
- **THEN** the client raises a scope error on the redirected request rather than following it
