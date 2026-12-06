# Game demo on the OWASP labs (ground truth)

Assets for `python -m ares.game_v0.labs_demo`. Each lab under `labs/owasp/` already
has a vulnerable `src/app.js` and a known-good `fixed/app.js`. This folder adds,
per lab, what the game needs and the lab's all-in-one `poc.sh` does not give
separately:

- `exploit.sh`: the attack alone, following the exploit contract
  (`TARGET` in the environment; exit 0 = attack worked, 1 = refused, 2 = unclear).
- `check.sh`: the "developers' tests": the legitimate use that must keep working.

The line `#@lib` in a script is replaced by the contents of `_lib.sh` when the
demo loads it, so every stored exploit is one self-contained file.

`demo.yaml` lists the labs and the known-bad fixes used to validate the verifier.

Everything binds 127.0.0.1 only. The lab apps need Node 22 or newer
(`node:sqlite`). The agents in this demo are scripted (`ares.game_v0.fakes`): the
demo shows that the loop, the verifier and the git layer work on real vulnerable
code with known answers. It is not evidence about any real agent.
