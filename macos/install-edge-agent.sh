#!/usr/bin/env bash
# Install the edge supervisor LaunchAgent (com.nexus.edge): every 60 s it makes
# sure the container runtime is up (colima if installed, else Docker Desktop), Caddy is running AND answering, and the tailscale serve
# route exists (with PROXY protocol once Caddy accepts it). Pair it with
# install-backend-agent.sh on hosts that run Caddy in colima. Also useful with
# the full com.nexus.stack agent, which only checks the edge once, at load.
#
# Idempotent: re-renders scripts/nexus-paths.sh and the plist, then re-bootstraps.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LA_DIR="$HOME/Library/LaunchAgents"
UID_NUM="$(id -u)"
mkdir -p "$LA_DIR" "$HOME/.nexus/logs"

COLIMA_BIN="$(command -v colima || true)"   # empty: Docker Desktop host
DOCKER_BIN="$(command -v docker || echo /Applications/Docker.app/Contents/Resources/bin/docker)"
TAILSCALE_BIN="/Applications/Tailscale.app/Contents/MacOS/Tailscale"
[[ -x "$TAILSCALE_BIN" ]] || TAILSCALE_BIN="$(command -v tailscale || true)"
if [[ -z "$COLIMA_BIN" && ! -d /Applications/Docker.app ]]; then
  echo "ERROR: neither colima nor Docker Desktop found" >&2; exit 1
fi
[[ -x "$DOCKER_BIN" ]] || { echo "ERROR: docker CLI not found (brew install docker)" >&2; exit 1; }
[[ -n "$TAILSCALE_BIN" ]] || echo "WARNING: tailscale not found; the route check will fail" >&2

sed -e "s#@COLIMA_BIN@#$COLIMA_BIN#g" \
    -e "s#@DOCKER_BIN@#$DOCKER_BIN#g" \
    -e "s#@TAILSCALE_BIN@#$TAILSCALE_BIN#g" \
    -e "s#@REPO_ROOT@#$REPO_ROOT#g" \
    "$REPO_ROOT/scripts/nexus-paths.sh.template" > "$REPO_ROOT/scripts/nexus-paths.sh"

# colima finds docker/limactl by PATH lookup, so the docker CLI's directory must
# be on the agent PATH (Docker Desktop keeps it under /Applications).
DOCKER_DIR="$(dirname "$DOCKER_BIN")"
PATH_VALUE="/opt/homebrew/bin:$DOCKER_DIR:/usr/bin:/bin:/usr/sbin:/sbin"
sed -e "s#@REPO_ROOT@#$REPO_ROOT#g" \
    -e "s#@HOME@#$HOME#g" \
    -e "s#@PATH@#$PATH_VALUE#g" \
    "$REPO_ROOT/macos/com.nexus.edge.plist.template" \
    > "$LA_DIR/com.nexus.edge.plist"
plutil -lint "$LA_DIR/com.nexus.edge.plist"

launchctl bootout "gui/$UID_NUM/com.nexus.edge" 2>/dev/null || true
launchctl bootstrap "gui/$UID_NUM" "$LA_DIR/com.nexus.edge.plist"
launchctl enable "gui/$UID_NUM/com.nexus.edge"

echo "com.nexus.edge bootstrapped (runs every 60 s). Verify:"
echo "  launchctl print gui/$UID_NUM/com.nexus.edge | grep -E 'state|last exit'"
echo "  tail ~/.nexus/logs/edge.err.log   # only written when it fixes something"
