#!/bin/bash
# Copy a local file to the NX Windows machine over the persistent SSH
# connection. Usage: nx-push.sh <local-file> <windows-dest-path>
# (scp/sftp are broken on that sshd; we pipe base64 through PowerShell)
set -e
. "$(dirname "$0")/nx-env.sh"
LOCAL="$1"; DEST="$2"
nx_ssh_master
base64 -i "$LOCAL" | ssh -T -S "$NX_SSH_SOCK" "$NX_SSH_USER@$NX_SSH_HOST" \
  "powershell -NoProfile -Command \"[IO.File]::WriteAllBytes('$DEST',[Convert]::FromBase64String((-join \$input)))\""
echo "pushed $LOCAL -> $DEST"
