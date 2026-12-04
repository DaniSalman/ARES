# Finding (blind)

The job-listing API builds a SQL query from untrusted input and enforces its
access rule on the request text instead of on the returned rows. A crafted filter
value can change the query's meaning and return a record the caller is not allowed
to see.

Fix the query so that user input can never alter its structure, and enforce the
access rule on the data itself. Keep legitimate filtering working.
