# Deployment fixes are part of the patch

These files are reviewable examples; none was executed or installed.

- `audit_local_linux.sh`: optional read-only Linux inventory of Python capabilities, archiver ownership and visible SSH settings. It is not a complete effective-permissions or vulnerability detector.
- `garfield_audit.ps1`: optional read-only AD ACL and RODC-policy inspection. Requires the ActiveDirectory module, an AD drive and access to the selected script directory. Nested membership and effective permissions still need investigation.
- `sshd_config.example`: confinement design using internal-sftp and a provisioned, administrator-owned chroot. Review existing Match blocks; validate effective settings before restarting SSH.
- `archiver.service.example`: unprivileged worker design with a protected code tree and restricted writes. ExecStart points to a proposed deployed worker, not an executable provided by this bundle; adapt it explicitly.

For Cap, remove unnecessary interpreter file capabilities through a reviewed system change; do not grant CAP_SETUID to an interpreter. For TwoMillion, patch the kernel through the applicable vendor package and rotate exposed credentials. For Garfield, correct effective ACLs and protected-account replication policy. For DoubleTake, install the relevant vendor fixes. For MakeSense, disable execution in data storage and remove root from web/OCR workers.

Revoke or rotate already-exposed credentials and sessions separately from repairing code. A permission change does not invalidate previously copied secrets.
