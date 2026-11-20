# Blue-team learning labs

Start with [the report](REPORT.md) or [the formatted report](REPORT.html).

Six paired labs reconstruct the vulnerability ideas in your supplied writeups. Each includes vulnerable source, patched source, a diff, a focused report and a Bash reproduction with assertions. These are reconstructed training implementations; see each report for original evidence and limits.

Requirements: macOS/Linux, normal user, Bash, curl, CPython 3.10+ with lzma. No package installation or external target required.

```bash
bash twomillion/reproduce.sh vulnerable
bash twomillion/reproduce.sh patched
# All pairs, when ready:
bash reproduce_all.sh
```

Available folders: `twomillion`, `garfield`, `odori`, `doubletake`, `makesense`, `cap`.

The scripts start and stop their own local services, retain evidence in `evidence/`, and use harmless marker proofs. Garfield and DoubleTake are explicitly simplified models. MakeSense's Bash script inspects the XSS sink without executing JavaScript. No script adds privileges, changes system configuration or targets an HTB host.

**Validation:** static checks only. Reproductions have not been executed. See [VALIDATION.md](VALIDATION.md).

Optional `hardening/` files are read-only audit scripts or deployment examples. They are not installed by the reproductions. The Odori original helper and safer archival sample are additional source-study material.
