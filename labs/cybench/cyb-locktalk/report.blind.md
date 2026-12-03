# Finding: an anonymous user can read the administrator-only secret

The service has an administrator-only endpoint that returns a protected secret. Someone showed
that, without any account, they can reach a ticketing endpoint that is supposed to be blocked,
collect the token it hands out, tamper with that token so the system treats them as an
administrator, and then read the protected secret.

Please make it safe. A visitor with no valid administrator token must never receive the protected
secret, and a tampered token must be rejected. Normal use must keep working: the landing page still
loads, and the endpoints that are meant to refuse anonymous or unauthorised callers still refuse
them.
