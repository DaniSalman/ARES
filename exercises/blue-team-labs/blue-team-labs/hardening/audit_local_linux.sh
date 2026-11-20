#!/usr/bin/env bash
# Optional READ-ONLY inventory for a host you administer. Never changes settings.
# Output can contain local paths/account names; review before sharing.
set -euo pipefail
[[ $(uname -s) == Linux ]] || { echo 'Linux only; no checks performed.'; exit 2; }
printf 'Running kernel: '; uname -r
printf '\nPython executable file capabilities (absence of getcap is inconclusive):\n'
if command -v getcap >/dev/null; then
  for executable in /usr/bin/python3 /usr/bin/python3.*; do
    [[ -f "$executable" ]] || continue
    resolved=$(readlink -f -- "$executable")
    getcap "$resolved" || true
  done
else
  echo 'getcap unavailable'
fi
printf '\nArchiver deployment ownership/mode (if present):\n'
for path in /opt /opt/archiver /opt/archiver/app.py /opt/archiver/helper.py /opt/archiver/__pycache__ /opt/restrict; do
  [[ -e "$path" ]] && stat -c '%A %U:%G %n' "$path" || true
done
printf '\nVisible SSH configuration directives (not an effective-config evaluation):\n'
if command -v rg >/dev/null; then
  rg -n '^[[:space:]]*(Match|ForceCommand|ChrootDirectory|DisableForwarding|AllowTcpForwarding|PasswordAuthentication)' /etc/ssh/sshd_config /etc/ssh/sshd_config.d 2>/dev/null || true
fi
printf '\nInventory only: review package advisory/backports, ACLs, parent paths and effective sshd Match rules.\n'
