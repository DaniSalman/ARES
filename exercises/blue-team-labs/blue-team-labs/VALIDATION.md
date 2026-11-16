# Validation — 15 November 2026

Performed without executing the lab applications or reproductions:

- Parsed 17 Python source files successfully.
- Checked 9 Bash files using `bash -n`.
- Parsed 7 embedded Python heredoc blocks in the Bash scripts.
- Confirmed all six diffs match the delivered vulnerable and patched source.
- Verified the Odori helper digest and equal-length cache-marker replacement.
- Checked report local links and HTML navigation anchors; HTML contains no executable script tags.
- Recorded filenames, page counts and SHA-256 fingerprints of the six source PDFs.
- Created and checked a SHA-256 file manifest and ZIP CRC integrity.

Not performed: runtime lab requests, proof scripts, browser JavaScript, AD/SSH/Docker operations, privileged code, host configuration changes, or the optional platform audit scripts. PowerShell and service/SSH examples were reviewed as text but not parsed by their platform tools. Static checks do not establish runtime exploit success or complete security of patched examples.

No runtime PASS results or simulated evidence are shipped. When you run a script, a PASS result is generated only after its assertions succeed; failed assertions stop the run. Evidence appears under `evidence/` at that time.
