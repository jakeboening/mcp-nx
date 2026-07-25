#!/bin/bash
# Run a command on the NX Windows machine over the persistent SSH master
# connection (started automatically). Settings: scripts/nx-env.sh.
. "$(dirname "$0")/nx-env.sh"
nx_ssh_master
exec ssh -T -S "$NX_SSH_SOCK" "$NX_SSH_USER@$NX_SSH_HOST" "$@"
