# Shared connection settings for the nx-*.sh helper scripts.
# Defaults are placeholders — put real values in scripts/nx-env.local.sh
# (gitignored), which overrides this file.
NX_SSH_USER="${NX_SSH_USER:-user}"
NX_SSH_HOST="${NX_SSH_HOST:-localhost}"
NX_SSH_PORT="${NX_SSH_PORT:-22}"
NX_SSH_KEY="${NX_SSH_KEY:-$HOME/.ssh/id_ed25519}"
NX_SSH_SOCK="${NX_SSH_SOCK:-$HOME/.ssh/sockets/nx-bridge}"

_local="$(dirname "${BASH_SOURCE[0]}")/nx-env.local.sh"
[ -f "$_local" ] && . "$_local"

nx_ssh_master() {
  if ! ssh -S "$NX_SSH_SOCK" -O check "$NX_SSH_USER@$NX_SSH_HOST" 2>/dev/null; then
    mkdir -p "$(dirname "$NX_SSH_SOCK")"
    ssh -M -S "$NX_SSH_SOCK" -o ControlPersist=8h -p "$NX_SSH_PORT" \
      -i "$NX_SSH_KEY" -o BatchMode=yes -fN "$NX_SSH_USER@$NX_SSH_HOST"
  fi
}
