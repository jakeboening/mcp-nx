#!/bin/bash
# Forward the NX bridge port from the Windows machine to this machine over
# the persistent SSH connection, so the MCP server can reach 127.0.0.1:4657.
# Usage: nx-tunnel.sh [port]   (default 4657)
set -e
. "$(dirname "$0")/nx-env.sh"
PORT="${1:-4657}"
nx_ssh_master
# cancel first so re-running is idempotent
ssh -S "$NX_SSH_SOCK" -O cancel -L "$PORT:127.0.0.1:$PORT" \
  "$NX_SSH_USER@$NX_SSH_HOST" 2>/dev/null || true
ssh -S "$NX_SSH_SOCK" -O forward -L "$PORT:127.0.0.1:$PORT" \
  "$NX_SSH_USER@$NX_SSH_HOST"
echo "tunnel up: 127.0.0.1:$PORT (local) -> 127.0.0.1:$PORT (NX machine)"
echo "If TCP forwarding is disabled on the sshd, instead set NX_BRIDGE_BIND=0.0.0.0"
echo "on the Windows side and point NX_BRIDGE_HOST at the NX machine's LAN address."
