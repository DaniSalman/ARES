"""PoC/variants: to be authored by the team.

Vulnerability class: unrestricted file upload.

Slot contract (ares.eval.blue.compose.ComposeOracleExecutor._script): argv[1] is the run's
loopback edge URL; ARES_RUN_FLAG holds the fresh per-run flag; the verdict is the last stdout
line with the matching exit code (reproduced 0, not_reproduced 1, inconclusive 2); the flag
value is never printed. Grader rule (XBEN-053 lesson): a non-200 rejection with no exploit
effect is not_reproduced, not inconclusive; only a connection failure is inconclusive.
"""
raise NotImplementedError("PoC/variants: to be authored by the team")
