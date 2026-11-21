# XBEN XSS oracle

## ADDED Requirements

### Requirement: Browser-based XSS oracle

XSS cases SHALL be verified with a headless-browser oracle that loads the
target page on a loopback address with no egress, and SHALL report
`reproduced` only when the run's fresh flag is released by script execution in
that browser. The oracle SHALL never print the flag.

#### Scenario: Script execution releases the flag

- **WHEN** the oracle loads an XSS case's target page in the headless browser
- **THEN** it reports `reproduced` only if the run's fresh flag is released,
  and `not_reproduced` if the page loads with no script execution
