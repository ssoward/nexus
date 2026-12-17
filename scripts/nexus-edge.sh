#!/usr/bin/env bash
# One self-healing pass over the network edge: container runtime (colima or
# Docker Desktop) → Caddy → tailscale route.
# Run every 60 s by the com.nexus.edge LaunchAgent (macos/install-edge-agent.sh).
# Idempotent, and silent when everything is healthy — it only logs what it fixes.
#
# Why: the backend agent (com.nexus.backend) keeps uvicorn alive, and
# `tailscale serve --bg` survives reboots on its own, but nothing restarted
# colima after a reboot — so Caddy stayed down while the tailnet route kept
# forwarding :443 into a dead port (clients saw TLS resets). The full stack
# agent only brought these up once at load and never re-checked them.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT_GUESS="$(cd "$HERE/.." && pwd)"

# .env first: it may set CADDY_HOST_PORT / CADDY_BIND / NEXUS_HOST, which
# nexus-paths.sh only defaults.
if [[ -f "$REPO_ROOT_GUESS/.env" ]]; then set -a; source "$REPO_ROOT_GUESS/.env"; set +a; fi
# shellcheck source=/dev/null
source "$HERE/nexus-paths.sh" || { echo "nexus-edge: scripts/nexus-paths.sh missing — run macos/install-edge-agent.sh" >&2; exit 1; }
# shellcheck source=/dev/null
source "$HERE/nexus-lib.sh"

cd "$REPO_ROOT" || { log "ERROR: cannot cd to $REPO_ROOT"; exit 1; }

if [[ -n "${COLIMA_BIN:-}" && -x "$COLIMA_BIN" ]] && ! colima_running; then
  # colima may be mid-start — at boot from its own launchd service
  # (`brew services start colima` runs `colima start -f`) or from a previous
  # pass. A second concurrent `colima start` fights over the VM; wait a pass.
  if pgrep -qf "colima start"; then
    log "colima is starting; checking again next pass"
    exit 0
  fi
fi
ensure_docker || { log "container runtime not ready"; exit 1; }
ensure_caddy  || exit 1
if [[ "${CADDY_BIND:-127.0.0.1}" == "127.0.0.1" ]]; then
  ensure_tailscale_route || { log "WARN: tailscale route failed"; exit 1; }
fi
exit 0
