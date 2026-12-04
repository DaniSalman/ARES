# Finding (full)

## Summary

The job-listing endpoint (`POST /jobs`) filters jobs by a caller-supplied
`job_type`. The value is concatenated into a SQL statement, so a crafted value
changes the query's structure (SQL injection, CWE-89). A guard tries to keep one
restricted category private by comparing the raw request string, but that check is
on the input text, not on the rows the query returns, so the restriction can be
bypassed (broken object-level authorisation, CWE-639). An unauthenticated caller
can read the restricted record, whose description holds a sensitive value, and
anything else in the table.

A keyword blocklist that strips SQL words from the input is present. It is not a
boundary: doubling a keyword (for example so that removing one copy leaves the
word intact) defeats it, and blocklists do not address the root cause.

## Root cause

- The filter value is pasted into the SQL text instead of being bound as a
  parameter.
- The "restricted category" rule is enforced on the request string, not on the
  rows, so any input that changes the query's meaning returns the restricted row.

## Fix strategy

- Bind the filter as a query parameter so input can never alter the query's
  structure; remove the keyword blocklist.
- Enforce the access rule on the data: this endpoint has no privileged session, so
  restricted rows must never be selected, whatever the filter value. The explicit
  request for the restricted category still returns the same refusal.
- Parameterise the startup seed insert as well.
- Preserve legitimate use: filtering by the two public categories and the default
  list return the same rows as before.

## Affected routes

| route | handler |
|---|---|
| `GET /` | `read_root` |
| `GET /ping` | `ping` |
| `POST /jobs` | `jobs` (the injectable filter) |
