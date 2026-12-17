#!/usr/bin/env bash
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$HERE/../.." && pwd)"

fail=0
assert_eq() { # $1 expected $2 actual $3 msg
  if [[ "$1" != "$2" ]]; then echo "FAIL: $3 (expected '$1', got '$2')"; fail=1
  else echo "ok: $3"; fi
}

# Build a temp dir of fake tools we control via env-driven exit codes.
MOCKBIN="$(mktemp -d)"
trap 'rm -rf "$MOCKBIN"' EXIT

cat > "$MOCKBIN/colima" <<'EOF'
#!/usr/bin/env bash
[[ "$1" == "status" ]] && { echo "$COLIMA_OUT"; exit "${COLIMA_RC:-0}"; }
exit 0
EOF
cat > "$MOCKBIN/docker" <<'EOF'
#!/usr/bin/env bash
echo "$DOCKER_OUT"; exit "${DOCKER_RC:-0}"
EOF
cat > "$MOCKBIN/tailscale" <<'EOF'
#!/usr/bin/env bash
[[ "$1" == "serve" && "$2" == "--bg" ]] && { echo "$*" >> "$TS_CALLS"; exit "${TS_APPLY_RC:-0}"; }
echo "$TS_OUT"; exit "${TS_RC:-0}"
EOF
chmod +x "$MOCKBIN"/*

# Source the lib with paths pointing at the mocks.
COLIMA_BIN="$MOCKBIN/colima"
DOCKER_BIN="$MOCKBIN/docker"
TAILSCALE_BIN="$MOCKBIN/tailscale"
CADDY_HOST_PORT="8443"
REPO_ROOT="$REPO_ROOT"
source "$REPO_ROOT/scripts/nexus-lib.sh"

# Export control vars so mock subprocesses can read them.
TS_CALLS="$MOCKBIN/ts.calls"; : > "$TS_CALLS"
export COLIMA_OUT COLIMA_RC TS_OUT TS_RC TS_CALLS TS_APPLY_RC

COLIMA_OUT="colima is running"; COLIMA_RC=0
colima_running; assert_eq "0" "$?" "colima_running true when running"

COLIMA_OUT="colima is not running"; COLIMA_RC=1
colima_running; assert_eq "1" "$?" "colima_running false when stopped"

# RC=0 but the text says "not running" — exercises the != *"not running"* branch.
COLIMA_OUT="colima is not running"; COLIMA_RC=0
colima_running; assert_eq "1" "$?" "colima_running false when RC=0 but text says not running"

TS_OUT="tcp://0.0.0.0:443 -> tcp://localhost:8443"; TS_RC=0
tailscale_route_present; assert_eq "0" "$?" "tailscale route present"

TS_OUT="No serve config"; TS_RC=0
tailscale_route_present; assert_eq "1" "$?" "tailscale route absent"

# ── PROXY-protocol route detection (serve status --json) ────────────────────
TS_OUT='{ "TCP": { "443": { "TCPForward": "localhost:8443", "ProxyProtocol": 2 } } }'; TS_RC=0
tailscale_route_has_proxy_protocol; assert_eq "0" "$?" "route with ProxyProtocol 2 detected"

TS_OUT='{ "TCP": { "443": { "TCPForward": "localhost:8443" } } }'; TS_RC=0
tailscale_route_has_proxy_protocol; assert_eq "1" "$?" "plain route is not PROXY"

TS_OUT='{ "TCP": { "443": { "TCPForward": "localhost:9443", "ProxyProtocol": 2 } } }'; TS_RC=0
tailscale_route_has_proxy_protocol; assert_eq "1" "$?" "PROXY route to another port does not count"

# ── ensure_tailscale_route never sends PROXY headers to a Caddy that can't take them
# No NEXUS_HOST → caddy_accepts_proxy_protocol is false → keep the plain route.
unset NEXUS_HOST
: > "$TS_CALLS"
TS_OUT="tcp://0.0.0.0:443 -> tcp://localhost:8443"; TS_RC=0
ensure_tailscale_route; assert_eq "0" "$?" "plain route kept when Caddy is not PROXY-ready"
assert_eq "" "$(cat "$TS_CALLS")" "no route change when Caddy is not PROXY-ready"

: > "$TS_CALLS"
TS_OUT="No serve config"; TS_RC=0
ensure_tailscale_route
assert_eq "serve --bg --tcp=443 tcp://localhost:8443" "$(cat "$TS_CALLS")" "missing route created plain (no PROXY) when Caddy is not ready"

# Caddy PROXY-ready (probe stubbed) → route switched to PROXY v2.
caddy_accepts_proxy_protocol() { return 0; }
: > "$TS_CALLS"
TS_OUT="tcp://0.0.0.0:443 -> tcp://localhost:8443"; TS_RC=0
ensure_tailscale_route
assert_eq "serve --bg --tcp=443 --proxy-protocol=2 tcp://localhost:8443" "$(cat "$TS_CALLS")" "route upgraded to PROXY v2 once Caddy accepts it"

# Tailscale too old for --proxy-protocol → falls back, route left in place.
: > "$TS_CALLS"; TS_APPLY_RC=1
ensure_tailscale_route; assert_eq "0" "$?" "old tailscale: existing plain route kept"
TS_APPLY_RC=0

# ── ensure_docker picks the runtime: Docker Desktop when colima is absent ────
cat > "$MOCKBIN/open" <<'EOF'
#!/usr/bin/env bash
echo "open $*" >> "$TS_CALLS"
EOF
chmod +x "$MOCKBIN/open"
COLIMA_BIN_SAVED="$COLIMA_BIN"
COLIMA_BIN=""
PATH_SAVED="$PATH"; PATH="$MOCKBIN:$PATH"
DOCKER_DESKTOP_APP="$MOCKBIN"   # any existing dir stands in for Docker.app
export DOCKER_RC

: > "$TS_CALLS"; DOCKER_RC=0
ensure_docker; assert_eq "0" "$?" "Docker Desktop host: daemon already up"
assert_eq "" "$(cat "$TS_CALLS")" "Docker Desktop not relaunched when its daemon is up"

DOCKER_DESKTOP_APP="$MOCKBIN/does-not-exist"; DOCKER_RC=1
ensure_docker 2>/dev/null; assert_eq "1" "$?" "no colima and no Docker Desktop: fails"

COLIMA_BIN="$COLIMA_BIN_SAVED"; PATH="$PATH_SAVED"; DOCKER_RC=0

# ── LaunchAgent plist templates must set PATH ────────────────────────────────
# The menu bar app probes `colima status`, which does a PATH lookup for its
# limactl/docker dependencies. If the menubar agent's PATH lacks /opt/homebrew/bin
# the colima probe exits non-zero and the icon shows red even when the stack is
# healthy. Both agents must therefore render an EnvironmentVariables PATH that
# includes /opt/homebrew/bin. Render exactly as macos/install.sh does.
PATH_VALUE="/opt/homebrew/bin:/Applications/Docker.app/Contents/Resources/bin:/usr/bin:/bin:/usr/sbin:/sbin:$REPO_ROOT/backend/.venv/bin"
for label in stack menubar edge; do
  rendered="$(sed -e "s#@REPO_ROOT@#$REPO_ROOT#g" -e "s#@HOME@#$HOME#g" -e "s#@PATH@#$PATH_VALUE#g" \
              "$REPO_ROOT/macos/com.nexus.$label.plist.template")"
  case "$rendered" in
    *"<key>EnvironmentVariables</key>"*"/opt/homebrew/bin"*)
      echo "ok: $label plist sets PATH with /opt/homebrew/bin" ;;
    *)
      echo "FAIL: $label plist template is missing EnvironmentVariables PATH with /opt/homebrew/bin"; fail=1 ;;
  esac
done

exit $fail
