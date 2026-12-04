Vulnerability class: access-control
Target: http://127.0.0.1:4050
Security finding (blind report: no reproduction details)
Title: Users can see data that isn't theirs
Severity: high
What it allows: Customers reported seeing information belonging to other accounts.
Observed impact: In testing, one signed-in account retrieved another account's private record through the service's read API. Please investigate the access-control handling and fix it.
