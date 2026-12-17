# Sourced helper functions for the Nexus launch scripts.
# Requires COLIMA_BIN, DOCKER_BIN, TAILSCALE_BIN, REPO_ROOT, CADDY_HOST_PORT in env
# (normally provided by nexus-paths.sh). NEXUS_HOST (from .env) enables the TLS
# probes below; without it they are skipped.

log() { echo "$(date '+%Y-%m-%dT%H:%M:%S') nexus: $*" >&2; }

colima_running() {
  local out
  out="$("$COLIMA_BIN" status 2>&1)" || return 1
  [[ "$out" == *"running"* && "$out" != *"not running"* ]]
}

caddy_running() {
  "$DOCKER_BIN" compose ps --format json 2>/dev/null \
    | grep -q '"State":"running"'
}

# Caddy answers a plain TLS request on its published port. Catches a container
# that is "running" but not serving (bad config, wrong cert, wedged).
caddy_answering() {
  [[ -n "${NEXUS_HOST:-}" ]] || return 0
  curl -sk --max-time 5 -o /dev/null \
    --resolve "${NEXUS_HOST}:${CADDY_HOST_PORT}:127.0.0.1" \
    "https://${NEXUS_HOST}:${CADDY_HOST_PORT}/"
}

# Caddy is running a Caddyfile with the proxy_protocol listener wrapper, i.e. it
# will accept the PROXY header `tailscale serve --proxy-protocol` prepends. An
# older Caddy config would choke on that header and fail every TLS handshake, so
# the route is only switched to PROXY mode once this passes.
caddy_accepts_proxy_protocol() {
  [[ -n "${NEXUS_HOST:-}" ]] || return 1
  curl -sk --max-time 5 -o /dev/null --haproxy-protocol \
    --resolve "${NEXUS_HOST}:${CADDY_HOST_PORT}:127.0.0.1" \
    "https://${NEXUS_HOST}:${CADDY_HOST_PORT}/"
}

# The :443 route forwards to Caddy WITH a PROXY v2 header, so Caddy (and through
# X-Real-IP, the backend's rate limits and audit rows) see the real tailnet
# client instead of a local forwarder address.
tailscale_route_has_proxy_protocol() {
  "$TAILSCALE_BIN" serve status --json 2>/dev/null | tr -d ' \t\n' \
    | grep -qF "\"TCPForward\":\"localhost:${CADDY_HOST_PORT}\",\"ProxyProtocol\":2"
}

tailscale_route_present() {
  # -F: match the port as a fixed string, not a regex. Requires Tailscale >= 1.40
  # (the `serve status` subcommand); errors are suppressed so a missing subcommand
  # simply reports "absent" and ensure_tailscale_route re-applies the route.
  "$TAILSCALE_BIN" serve status 2>/dev/null | grep -qF "$CADDY_HOST_PORT"
}

backend_healthy() {
  curl -fsS --max-time 3 http://127.0.0.1:8000/api/health >/dev/null 2>&1
}

# Bring colima up and wait until the docker socket answers (bounded).
ensure_colima() {
  if colima_running; then return 0; fi
  log "starting colima"
  "$COLIMA_BIN" start || return 1
  for _ in $(seq 1 30); do
    "$DOCKER_BIN" info >/dev/null 2>&1 && return 0
    sleep 2
  done
  log "ERROR: docker did not become ready"
  return 1
}

# Docker Desktop hosts (no colima): the daemon lives in the GUI app, which does
# not restart itself if it quits. `open -a` returns long before the socket
# accepts connections, so wait (bounded).
DOCKER_DESKTOP_APP="${DOCKER_DESKTOP_APP:-/Applications/Docker.app}"
ensure_docker_desktop() {
  "$DOCKER_BIN" info >/dev/null 2>&1 && return 0
  [[ -d "$DOCKER_DESKTOP_APP" ]] || { log "ERROR: no colima and no Docker Desktop at $DOCKER_DESKTOP_APP"; return 1; }
  log "starting Docker Desktop"
  open -a "$DOCKER_DESKTOP_APP" || return 1
  for _ in $(seq 1 45); do
    "$DOCKER_BIN" info >/dev/null 2>&1 && return 0
    sleep 2
  done
  log "ERROR: Docker Desktop did not become ready"
  return 1
}

# Whichever container runtime this host uses: colima if installed, else Docker Desktop.
ensure_docker() {
  if [[ -n "${COLIMA_BIN:-}" && -x "$COLIMA_BIN" ]]; then
    ensure_colima
  else
    ensure_docker_desktop
  fi
}

ensure_caddy() {
  if caddy_running; then
    caddy_answering && return 0
    log "Caddy container is up but not answering on :${CADDY_HOST_PORT}; restarting it"
    ( cd "$REPO_ROOT" && "$DOCKER_BIN" compose restart caddy ) \
      || { log "ERROR: Caddy restart failed"; return 1; }
    return 0
  fi
  log "starting Caddy"
  ( cd "$REPO_ROOT" && "$DOCKER_BIN" compose up -d caddy ) \
    || { log "ERROR: Caddy failed to start"; return 1; }
}

ensure_tailscale_route() {
  tailscale_route_has_proxy_protocol && return 0
  if caddy_accepts_proxy_protocol; then
    log "applying tailscale serve route :443 -> ${CADDY_HOST_PORT} (PROXY protocol v2)"
    "$TAILSCALE_BIN" serve --bg --tcp=443 --proxy-protocol=2 "tcp://localhost:${CADDY_HOST_PORT}" \
      && return 0
    log "WARN: tailscale serve --proxy-protocol failed (Tailscale too old?); client IPs will not reach the backend"
  fi
  # Caddy not ready for PROXY headers (or Tailscale can't send them): keep or
  # create a plain route rather than breaking every TLS handshake.
  tailscale_route_present && return 0
  log "applying tailscale serve route :443 -> ${CADDY_HOST_PORT}"
  "$TAILSCALE_BIN" serve --bg --tcp=443 "tcp://localhost:${CADDY_HOST_PORT}"
}
