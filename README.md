# Nexus — Secure Web Terminal Gateway

> Run native terminal sessions on your Mac or Linux server and access them from any browser — including mobile — over your private Tailscale network. Built for developers who want full shell access everywhere without exposing SSH to the internet.

---

## Screenshots

**Desktop** — grid layout with sidebar, multiple sessions, Claude Code running in the active pane

![Nexus desktop](docs/screenshot-desktop.png)

**Mobile** — full-screen terminal with quick-access keybar, keyboard-aware viewport, swipe to switch sessions

![Nexus mobile](docs/screenshot-mobile.jpg)

---

## What is Nexus?

Nexus is a self-hosted web terminal gateway. It opens real PTY processes (bash, zsh, Python, Claude Code, or any command) directly on your server and streams them to a browser over WebSocket. No Docker containers for your sessions, no SSH tunnels, no cloud relay — just a thin FastAPI layer that turns your terminal into a browser tab.

Typical uses:
- **Claude Code on the go** — run multiple AI coding agents from your phone while away from your desk
- **Remote shell access** — full terminal from any device on your Tailscale network without opening SSH
- **Parallel agent orchestration** — open 6 Claude Code sessions, watch them work in the grid, and use the Orchestrator to coordinate them automatically

---

## Key Features

### Terminal & Sessions
- **Native PTY sessions** — real OS processes (`os.openpty`), not containers; full color, Unicode, resize
- **Up to 6 concurrent sessions** — configurable; each session persists until explicitly closed or the process exits
- **Grid, Priority and Focus layouts** — switch between an equal-size grid, an 80/20 split that auto-promotes the most active session, and **Focus**, where one shell fills the terminal area and a tab strip (name, status/idle dot, `1`–`6` hint) switches between shells. `Ctrl`/`Cmd`+`Shift`+`Enter` flips between Focus and your last multi-shell layout. Grid ↔ Focus is a pure CSS change — no pane remounts, so shells stay connected and keep their scrollback; background shells in Focus stay mounted at full size, so their PTY geometry is already correct when you switch to them
- **Full screen** — the expand icon in the header (or `Ctrl`/`Cmd`+`Shift`+`F`) hides the sidebar, header, embedded page and version badge so the shells get the whole window, in any layout. The tab strip stays as the only chrome and carries the layout switcher and exit button. On Chromium desktop browsers it also enters browser fullscreen with the [Keyboard Lock API](https://developer.mozilla.org/en-US/docs/Web/API/Keyboard_API) holding `Esc`, so a quick `Esc` still reaches vim / Claude Code and only *holding* `Esc` exits; on Safari, Firefox and mobile (where `Esc` would be swallowed) it only hides the app chrome. `Esc` is never bound by Nexus itself
- **Keyboard shell switching** — `Ctrl`/`Cmd`+`1`–`6` jumps to shell N and `Ctrl`/`Cmd`+`Shift`+`[` / `]` steps to the previous / next shell, in every layout. All layout shortcuts are captured before xterm, so they never reach the shell (`Ctrl`+`N` passes through when there is no shell N). On macOS, browsers reserve `Cmd`+`1`–`9` for tab switching — use `Ctrl`
- **Draggable resize handles** — drag the sidebar's right edge to resize it (160–520 px); drag the divider between the terminal area and an embedded page to adjust the split (20–80%); desktop only; all sidebar tab panels (Sessions, Orchestrator, Pages) fill the resized width
- **Build version badge** — commit hash and UTC build timestamp displayed in the bottom-left corner on desktop for instant deploy verification
- **Multi-tab support** — open the same session in multiple browser tabs; all tabs share one PTY reader
- **Paste that works everywhere** — desktop `Cmd`/`Ctrl`+`V`, right-click paste, mobile long-press and the keybar **Paste** button all go through one path: newlines become CR, and when the running app has enabled bracketed paste (Claude Code, zsh, vim) the text is wrapped in `ESC[200~ … ESC[201~` and sent as a single frame, so a multi-line paste lands as one block instead of submitting line by line. Embedded paste markers are stripped so clipboard content cannot break out of the bracket and run as typed commands. Pastes up to 256,000 characters are accepted; anything larger is refused with a visible warning rather than silently dropped
- **Display zoom (A− / A+)** — scale the whole interface *and* the terminal font for small or high-density screens: header buttons, `Ctrl`/`Cmd` `+` `−` `0`, or independent interface/terminal controls in Settings → Display. Persisted per device; the terminal refits and re-reports its geometry to the PTY on every change. See [Display & Accessibility](#display--accessibility)
- **Output history on attach** — opening an already-running session replays the server-side ring buffer (up to 512 KB of recent output), tmux-attach style, so you see what happened before you connected — from any device or tab. Full-screen TUIs that use the alternate screen buffer (Claude Code, vim, less) are detected and *not* raw-replayed — the backend instead nudges the app to emit one clean full repaint via `SIGWINCH`, avoiding the "old text bleeding under the new prompt" overlay that raw replay of alt-screen frames causes (desktop and mobile alike)
- **Session recovery** — enabled via `recovery.enabled` in `config.yml`: on graceful shutdown, ring buffers are serialized (AES-GCM encrypted at rest) to `~/.nexus/recovery.enc`. After a restart those sessions show a `recovering` badge and are re-spawned **lazily on their first reconnect** — simply reopening the app re-attaches each one (its PTY respawns and buffered output replays, within `recovery.ttl_hours`) and flips it back to `running`. Open tabs survive the restart on their own: the backend closes their sockets with `1012` (service restart) instead of reporting the process as exited, and the client keeps retrying for about 45 s, then reattaches with replay. The file is a one-shot snapshot — startup loads it into memory and deletes it, so a later crash or `kill -9` never "recovers" stale scrollback from an old shutdown. Scrollback often contains secrets, so the file is encrypted with the app's derived key and written `0600`.
- **Visibility-triggered reconnect** — returning from a backgrounded tab automatically reconnects WebSocket and replays missed output
- **Inactivity detection** — amber pulsing border and sidebar badge after 60 seconds of no output

### Security & Authentication
- **Passwordless biometric login** — one tap of Face ID / Touch ID / hardware key signs you in; no username or password required
- **Passkey / WebAuthn (FIDO2)** — `py-webauthn` server + `@simplewebauthn/browser`; multiple keys per account; add, rename, and remove from Settings; user-verification enforced at both registration and authentication
- **TOTP two-factor** — Google Authenticator, Authy, 1Password; QR setup in the login flow; replay protection
- **Email OTP** — 6-digit codes via SMTP, bcrypt-hashed, 10-minute TTL, single-use
- **MFA method selector** — when multiple methods are registered, login presents an Okta-style card picker (Face ID / Authenticator / Email); only registered methods are shown
- **Flexible MFA switching** — verify with any factor you have *enrolled* (passkey, authenticator app, or e-mail codes) from the login verification screen; the password alone can never turn on a factor you did not enrol, and every default-method change is audited and e-mailed to you
- **Step-up verification** — changing your password, e-mail or passkeys, adding an authenticator, toggling e-mail codes, or deleting the account asks you to re-verify a second factor if the session's last verification is older than 5 minutes, so a stolen cookie cannot be turned into a permanent takeover
- **E-mail codes are opt-in** — off by default; enable them in Settings → Security (step-up required) if you want a mailbox fallback
- **Security notifications** — password, e-mail, MFA-method, passkey and recovery changes send a plain-text e-mail to the account address (and, for e-mail changes, to the old address too) when SMTP is configured
- **Account recovery** — "Lost access to authenticator?" emails a single-use reset link (15-min TTL)
- **Strong password enforcement** — 16+ chars, upper/lower/digit/special required
- **Account lockout** — 5 failed password/OTP attempts → 15-minute lockout of the credential endpoints; already-signed-in devices and passkey sign-in are unaffected, so a remote guesser cannot lock the owner out
- **JWT revocation** — logout, password change, and email change immediately invalidate the current token
- **Rate limiting** — every sensitive endpoint protected via slowapi (see Security section for full table)
- **Secure by default** — httpOnly/Secure/SameSite=Strict cookies; strict CSP; HSTS with preload; WebAuthn UV enforced; no Swagger/ReDoc in production

### Mobile & PWA
- **Full-screen mobile layout** — hamburger opens a solid overlay sidebar; terminal fills 100% of the visible viewport; no empty space when the keyboard is hidden
- **Keyboard-aware viewport** — on touch devices the layout height tracks `visualViewport` (mirrored into a `--app-height` CSS variable), so when the soft keyboard opens the whole layout shrinks to the visible area and the terminal refits — the cursor line and keybar stay above the keyboard instead of hiding behind it (iOS ignores `interactive-widget=resizes-content`, which is still set for Android)
- **iOS/Android keyboard support** — quick-access keybar (Tab, ^C, Paste, arrows, ESC, ^D); Mic button for voice-to-text
- **Readable on small screens** — the A− / A+ zoom in the header scales chrome and terminal text together (persisted per device), so a phone-sized viewport can be dialled up without browser pinch-zoom breaking the layout
- **Correct column count** — xterm waits for custom fonts (`document.fonts.ready`) before measuring character width, so the PTY always gets the right column count
- **Swipe to switch sessions** — horizontal swipe gesture on mobile switches between sessions
- **Drag to scroll output** — a vertical one-finger drag (with momentum) scrolls back through terminal history. In full-screen TUIs that use the alternate screen (Claude Code, `less`, `vim`), where xterm.js's native touch scrolling does nothing, the drag is sent as mouse-wheel reports (or arrow keys if the app has not enabled mouse tracking) so the app scrolls its own view. Taps still raise the keyboard and horizontal swipes still switch sessions
- **Persistent sessions** — the `__Host-access_token` cookie survives app/browser restarts and is slid forward on every refresh (30-day TTL), so day to day a session only ends on explicit logout or a credential change (password/email/MFA recovery); applies to every login method, including passkey/biometric. A hard re-authentication ceiling of 30 days from the *original* login (`session.absolute_max_hours: 720`, unaffected by refreshes) caps how long a stolen cookie stays usable; set it to `0` to disable

### Orchestration & Automation
- **Orchestrator panel** — sidebar tab showing real-time state (WORKING / WAITING / ASKING / BUSY) for every session; batch-send to all WAITING sessions at once; voice-to-text input
- **`wctl.py` CLI** — zero-dependency Python CLI wrapping the orchestration API; supports `states`, `buffer`, `send`, `wait`, and `broadcast` commands for scripted pipelines
- **Mastermind** — paste the `/mastermind` command into a Claude Code session to activate an autonomous coordinator that reads all session buffers, decides what to type, and reschedules itself via `CronCreate`

### Settings & Account Management
- **Settings panel** — Profile (change email), Display (interface scale + terminal font size), Security (enrolled factors, e-mail codes on/off, change password), Passkeys (list/add/remove keys — the last passkey cannot be removed unless another factor is enrolled), Danger Zone (delete account with typed confirmation). Account-changing actions prompt for step-up verification when needed
- **Web page embedding** — embed HTTPS pages as sandboxed iframes (`allow-scripts allow-forms allow-popups`, never `allow-same-origin`) in a split panel alongside terminals (desktop) or full-screen overlay (mobile)
- **Workspace grouping** — named, color-coded groups for organizing sessions
- **Prometheus metrics** — `GET /api/metrics` exposes `sessions_active`, `ws_connections`, `pty_bytes_read`, uptime
- **Structured JSON logging** — configurable via `log_format: json`; includes `user_id`, `session_id`, IP context
- **Auto TLS renewal** — background task renews Tailscale cert every 6 hours when within 30 days of expiry

---

## Architecture

```
Browser (HTTPS / WSS)
  └─ Caddy 2 in Docker  (TLS termination · static files · reverse proxy)
       └─ FastAPI on host:8000  (auth · sessions · WebSocket)
            ├─ SQLite  (~/.nexus/nexus.db)
            └─ PTY processes on host  (bash, zsh, python3, claude, …)
```

### Why the backend runs on the host (not in Docker)

Sessions are native PTY processes (`os.openpty()` + `subprocess.Popen`). The backend must run directly on the host to spawn processes with the user's environment, dotfiles, and ssh-agent. Caddy stays in Docker and proxies to `host.docker.internal:8000`.

### PTY broadcaster

One asyncio reader task per session fans PTY output to N subscriber queues (one per WebSocket tab). This eliminates the race condition where two `os.read()` calls on the same fd would each steal half the output.

---

## Prerequisites

| Tool | Version | Notes |
|------|---------|-------|
| Python | 3.11+ | Backend |
| Node.js | 18+ | Frontend build |
| Docker + Compose | any recent | Caddy only — [Colima](https://github.com/abiosoft/colima) (free) recommended over Docker Desktop. Not needed for a [localhost-only run](#running-without-docker-caddy-or-tailscale) |
| Tailscale | any | For HTTPS via `.ts.net` cert. Not needed for a [localhost-only run](#running-without-docker-caddy-or-tailscale) |
| `openssl` | system | Secret generation |

---

## Quick Start

### 1. Clone

```bash
git clone https://github.com/YOUR_USERNAME/nexus
cd nexus
```

### 2. Generate secrets

```bash
echo "APP_SECRET=$(openssl rand -hex 32)" > .env
echo "JWT_SECRET=$(openssl rand -hex 32)" >> .env
echo "CRYPTO_SALT=$(openssl rand -hex 16)" >> .env
```

### 2b. Configure Email OTP (optional)

If you want users to authenticate via email code instead of an authenticator app, add SMTP credentials:

```bash
cat >> .env <<'EOF'
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your-email@gmail.com
SMTP_PASSWORD=your-app-specific-password
SMTP_FROM=Nexus <your-email@gmail.com>
EOF
```

> **Gmail users:** Create an [App Password](https://myaccount.google.com/apppasswords) (requires 2FA enabled on your Google account). Use the 16-character app password as `SMTP_PASSWORD`.

Without SMTP configured, users can still register and use TOTP (authenticator app) for MFA. The "Email Code" option is always visible on the login screen; switching to it when SMTP is not configured returns a descriptive error rather than a generic failure.

### 3. Configure Tailscale HTTPS (recommended)

Nexus is designed to be accessed over your Tailscale private network. Tailscale provides automatic HTTPS via Let's Encrypt for every machine on your tailnet.

> **Why HTTPS is required:** `.ts.net` domains are on Chrome's and Firefox's HSTS preload list. Browsers unconditionally upgrade all requests to HTTPS, so plain HTTP will never load — you must have a valid TLS cert.

#### a. Install Tailscale and log in

```bash
# macOS
brew install tailscale
sudo tailscale up

# Linux
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

Confirm the machine is visible in your tailnet:

```bash
tailscale status        # should show your machine as online
tailscale ip -4         # e.g. 100.x.x.x
```

#### b. Provision a TLS certificate

```bash
sudo tailscale cert <your-machine>.tail<id>.ts.net
```

Copy the cert and key into the repo's `certs/` directory (gitignored):

```bash
cp <hostname>.tail<id>.ts.net.crt /path/to/nexus/certs/
cp <hostname>.tail<id>.ts.net.key /path/to/nexus/certs/
```

#### c. Update the Caddyfile

Replace the hostname and cert paths in `Caddyfile`:

```caddy
your-machine.tail12345.ts.net {
  tls /certs/your-machine.tail12345.ts.net.crt \
      /certs/your-machine.tail12345.ts.net.key
  ...
}
```

#### d. Renew certificates

Tailscale certificates expire every ~90 days. Enable auto-renewal so this is handled for you:

```bash
# .env
TLS_AUTO_RENEW=true
```

The backend then checks the certificate on startup and every 6 hours. Once it has
under 30 days left, it runs `tailscale cert`, atomically replaces
`certs/<domain>.{crt,key}`, and restarts the `nexus-caddy-1` container so Caddy
picks up the new cert (the Caddyfile runs with `admin off`, so an in-place
`caddy reload` is not possible; open terminals reconnect on their own).

The flag is normally all you need — the hostname to renew is resolved in this order:

1. `TLS_DOMAIN`, if set
2. `tls.domain` in `config.yml`
3. `NEXUS_HOST` — what docker-compose names the cert file after
4. `webauthn.rp_id` — which already has to equal the hostname users reach the app on

Step 4 matters on the primary host, which relies on docker-compose's `NEXUS_HOST`
default and therefore sets neither of the first three. If no hostname can be
resolved, the backend logs a warning at startup rather than quietly skipping
renewal.

To renew by hand instead:

```bash
tailscale cert <hostname>.tail<id>.ts.net
cp <new files> certs/
docker compose restart caddy
```

On Linux, `tailscale cert` is refused (`Access denied: cert access denied`) unless
the user running the backend is the Tailscale operator. Grant it once with
`sudo tailscale set --operator=$USER`, or auto-renewal fails every 6 hours until the
cert expires.

On macOS `tailscale cert` does not require `sudo`, and the CLI is not on `PATH` —
it lives at `/Applications/Tailscale.app/Contents/MacOS/Tailscale`. Auto-renewal
resolves that path itself, so it also works under launchd.

### 4. Build frontend

```bash
cd frontend
npm install
npm run build
cd ..
```

### 5. Start Caddy

```bash
# Install Colima (macOS, free Docker Desktop alternative)
brew install colima docker docker-compose
colima start

# Start Caddy
docker compose up -d
```

`docker compose` refuses to start unless `NEXUS_HOST` is set in `.env` — the hostname is machine-specific and no tracked file carries a default.

#### 5a. Tailnet-only exposure: Caddy on loopback + `tailscale serve` (the default)

The compose file publishes Caddy on **`${CADDY_BIND:-127.0.0.1}:${CADDY_HOST_PORT:-8443}`**. Bound to loopback, the TLS port is reachable only on the machine itself; `tailscale serve` then forwards `:443` on the machine's *tailnet* address to it. Nothing on the LAN or Wi-Fi can reach Caddy, which is what "access via Tailscale only" in the checklist actually requires. (Publishing on `0.0.0.0:443`, the previous default, exposed the login page to every peer on the local network.) `start.sh` sets up the `tailscale serve` route automatically when `CADDY_BIND` is loopback; to do it by hand:

```bash
# path differs if installed from the Mac App Store vs Homebrew
TS=/Applications/Tailscale.app/Contents/MacOS/Tailscale
"$TS" funnel --https=443 off          # ensure Funnel is off (tailnet-only)
"$TS" serve reset
docker compose restart caddy          # load the Caddyfile's proxy_protocol listener FIRST
"$TS" serve --bg --tcp=443 --proxy-protocol=2 tcp://localhost:8443   # persists across reboots
"$TS" serve status --json             # verify: "ProxyProtocol": 2
```

**Real client IPs (`--proxy-protocol=2`).** `tailscale serve` is a plain TCP forward, so without it every request reaches Caddy from the same local forwarder address — and the backend keys rate limits and audit rows on that one address, so all clients share one rate-limit bucket. With `--proxy-protocol=2` Tailscale prepends a PROXY header carrying the real tailnet address; the Caddyfile's `proxy_protocol` listener wrapper reads it (trusted only from loopback/private ranges, so keep `CADDY_BIND` on loopback), and it flows to the backend as `X-Real-IP`. Order matters: a Caddy still running a Caddyfile *without* the wrapper fails every TLS handshake once the route sends PROXY headers, so restart Caddy before switching the route. `start.sh` and the macOS edge agent do this for you — they only switch the route after probing that Caddy accepts a PROXY header (`curl --haproxy-protocol`), and otherwise keep a plain route.

Sanity check from another tailnet device: `curl -s https://<your-machine>.tail<id>.ts.net/api/health` → `{"status":"healthy"}`. From the LAN (not the tailnet) the port must be unreachable.

This also sidesteps two macOS problems: colima does not reliably forward privileged ports (`80`/`443`) from its VM, and Mac App Store Tailscale uses userspace networking, so traffic to the tailnet IP does not automatically reach host sockets.

If you must publish directly on a host interface (e.g. Linux without `tailscale serve`), set `CADDY_BIND` to the machine's Tailscale IPv4 (`tailscale ip -4`) rather than `0.0.0.0`, and `CADDY_HOST_PORT=443`. Recreate Caddy after any change: `docker compose up -d --force-recreate caddy`.

### 6. Start backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd ..
source .env
export CONFIG_PATH="$PWD/config.yml"
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Or run `./start.sh` from the repo root — it handles venv, frontend build, Docker, and backend in one command.
It is safe to re-run: the frontend rebuilds only when a build input is newer than the last build, the Docker
daemon is launched if it isn't already up, and a healthy backend already on port 8000 is left running.

#### Running without Docker, Caddy, or Tailscale

On hosts where Docker and the Tailscale system extension can't be installed (an MDM/Jamf-managed Mac, for
instance), Nexus can run entirely on plain `http://localhost:8000` — uvicorn serves the built UI itself, so
Caddy is not needed to put the app on an origin:

```bash
./scripts/nexus-local.sh
```

The script loads `.env`, points `CONFIG_PATH` at `config.yml`, sets `STATIC_DIR` so the SPA is served from
`static/`, and execs uvicorn on `127.0.0.1:8000`. Like `start.sh`, it is safe to re-run: a healthy backend
already on the port is left alone, and anything else holding the port is reported rather than worked around.
Override the bind with `NEXUS_BIND_HOST` / `NEXUS_BIND_PORT`.

It requires two machine-local settings in `.env` so WebAuthn and TLS renewal don't reach for the tailnet
hostname in `config.yml`:

```bash
# .env (machine-local)
RP_ID=localhost
WEBAUTHN_ORIGIN=http://localhost:8000
```

With `rp_id` left at `localhost`, `tls_domain` resolves empty and TLS auto-renewal stays off, so the backend
never invokes the `tailscale` CLI. Everything is same-origin on `:8000`, which satisfies the app's
`connect-src 'self'` CSP for both the relative `/api` calls and the `ws://` terminal upgrade.

Three caveats specific to this mode:

- **Use Chrome or Firefox, not Safari.** The session cookie is set `Secure`, and only browsers that treat
  `localhost` as a trustworthy origin will store it over plain HTTP. Chrome and Firefox do; Safari does not,
  so login there appears to succeed but never persists. Front the app with a real HTTPS cert if you need Safari.
- **Email-OTP MFA is unavailable** unless `SMTP_*` is configured — enrol TOTP (or a passkey, which works on
  `localhost` since browsers treat it as a secure context).
- **No remote access.** The backend binds loopback only; this is a single-machine setup with no tailnet.

### Run as a macOS menu bar app (launch at login)

A native macOS menu bar app manages the entire Nexus stack — status at a glance, one-click start/stop, and automatic bring-up at every login, no terminal required.

#### Prerequisites

| Tool | Notes |
|------|-------|
| Xcode Command Line Tools | Provides `swift` for building the app — `xcode-select --install` |
| colima | Docker VM (`brew install colima`) |
| Docker + Compose | Required by Caddy |
| Tailscale | HTTPS on `.ts.net` |

#### Install

```bash
bash macos/install.sh
```

`install.sh` runs once and sets everything up:

- Runs `scripts/nexus-setup.sh` (creates venv, installs Python deps, builds frontend, copies `dist/` → `static/`)
- Renders `scripts/nexus-paths.sh` from the template (tool paths for the launch script)
- Builds and ad-hoc-signs `/Applications/Nexus.app` (the menu bar app)
- Writes `~/Library/LaunchAgents/com.nexus.stack.plist` — starts the Nexus stack at login and keeps the backend alive (KeepAlive + auto-restart on crash)
- Writes `~/Library/LaunchAgents/com.nexus.menubar.plist` — starts the menu bar app at login (toggled by "Launch at Login")
- Writes `~/.nexus/menubar.json` with `hostUrl` derived from `config.yml`
- Logs land in `~/.nexus/logs/`
- Bootstraps the stack agent immediately so the backend starts without a re-login

#### Menu actions

| Action | What it does |
|--------|-------------|
| **Colored dots** | Live status — colima / Caddy / Tailscale / backend, polled every 5 s. The menu bar icon shows the worst state: 🟢 up · 🟡 starting · ⚪️ unknown · 🔴 down. Whenever the icon is **not** green, each component's state is appended to `~/.nexus/logs/menubar.err.log` so the offending probe is easy to find (the log stays quiet while everything is healthy). |
| **Start All** | Starts colima → Caddy → tailscale serve route → backend |
| **Stop All** | Stops the backend and Caddy; intentionally **leaves colima and the tailscale serve route running** |
| **Restart** | Restarts the backend stack agent (`kickstart -k`); colima and the tailscale route stay up |
| **Open in Browser** | Opens `hostUrl` from `~/.nexus/menubar.json` in the default browser |
| **View Logs** | Opens `~/.nexus/logs/` in Finder |
| **Launch at Login** | Toggles the `com.nexus.menubar` LaunchAgent (the stack agent is unaffected) |
| **Quit** | Quits the menu bar app; the `com.nexus.stack` agent continues running |

> **Stack agent vs. menu bar app:** The `com.nexus.stack` LaunchAgent (KeepAlive) is what actually starts the Nexus stack at login and restarts the backend on crash. Quitting the menu bar app does **not** stop the running stack.

#### After dependency changes

Re-run the setup script whenever Python or Node dependencies change (it is intentionally kept out of the fast launch loop):

```bash
bash scripts/nexus-setup.sh
```

#### Uninstall

```bash
bash macos/uninstall.sh
```

Uninstalls both LaunchAgents, removes their plists from `~/Library/LaunchAgents/`, and deletes `/Applications/Nexus.app`. Your `~/.nexus/` data (database, logs, config) is left intact.

#### Troubleshooting

| Symptom | Cause / fix |
|---------|-------------|
| **No icon in the menu bar** | The app hasn't been launched yet (`install.sh` only loads the stack agent). Open `/Applications/Nexus.app`, or enable **Launch at Login**. On notched MacBooks the icon can hide behind the notch when the bar is crowded. |
| **A dot is white (`⚪️`)** | That component's status couldn't be read (probe returned *unknown*), distinct from red (down). Check the component manually and see the logs below. |
| **Icon is red but the stack is actually healthy** | When the icon isn't green the app logs the offending component to `~/.nexus/logs/menubar.err.log` (e.g. `overall=down \| … tailscale=down(no route) …`) — check there first. Two known causes: **(1) colima** — `colima status` does a `PATH` lookup for its `limactl`/`docker` dependencies, so the `com.nexus.menubar` agent's `PATH` must include `/opt/homebrew/bin` (verify with `launchctl print gui/$(id -u)/com.nexus.menubar \| grep -A3 EnvironmentVariables`). **(2) tailscale** — the Mac App Store Tailscale CLI talks to the GUI app and fails (`CLIError error 3`) when spawned directly from the background agent; the probe works around this by invoking it through a login shell (`/bin/bash -lc`). Either way, re-run `bash macos/install.sh` to rebuild the app + re-render the plist, then re-login. |
| **Backend won't start / crash-loops** | `tail -f ~/.nexus/logs/stack.err.log`. Common causes: `colima` can't find `docker` on the agent `PATH`, or the venv/`static/` aren't built (run `scripts/nexus-setup.sh`). |
| **Stack status** | `launchctl print gui/$(id -u)/com.nexus.stack` (look for `state` and `pid`). |
| **Verify reachability** | `curl -fsS http://127.0.0.1:8000/api/health` (local) and `curl -ks https://<host>/api/health` (via Tailscale). |

Logs live in `~/.nexus/logs/` (`stack.out.log` / `stack.err.log` for the backend stack, `menubar.*.log` for the app — `menubar.err.log` records per-component state whenever the icon isn't green). The menu bar app is **single-instance** — opening it while a copy is already running (or while the login agent has launched one) is a no-op, so you never get duplicate icons.

> **Note:** The stack launches at **login** (user-session LaunchAgent), not before login, because the backend spawns PTY processes that require the user's environment and dotfiles. A pre-login root LaunchDaemon is not used. M1/remote install is not yet covered — this iteration supports M5 (local) only.

#### Backend-only supervisor (hosts where Caddy runs independently)

On a host that runs Caddy separately (e.g. a plain `nexus-caddy-1` Docker container) and does **not** use colima or the full `com.nexus.stack` agent, the only unsupervised piece is the uvicorn backend. Install a minimal supervisor that keeps just the backend alive (KeepAlive + restart on crash/reboot):

```bash
bash macos/install-backend-agent.sh
```

This renders and bootstraps `com.nexus.backend` (running `scripts/nexus-backend.sh`, which sources `.env`, sets `CONFIG_PATH`, and execs uvicorn on `127.0.0.1:8000`). It boots out any prior copy and kills a stray hand-launched uvicorn first so the port is handed cleanly to the supervised process. Logs: `~/.nexus/logs/backend.{out,err}.log`. Verify with `launchctl print gui/$(id -u)/com.nexus.backend | grep -i state` and `curl -fsS http://127.0.0.1:8000/api/health`. Do **not** run this alongside the full `com.nexus.stack` agent — both bind `:8000`.

#### Edge supervisor (colima or Docker Desktop + Caddy + tailscale route)

`com.nexus.backend` keeps only uvicorn alive. If Caddy runs in **colima**, nothing restarts colima after a reboot, so Caddy stays down while the persisted `tailscale serve` route keeps forwarding `:443` into a dead port — browsers see a TLS reset ("connection reset by peer"). Install the edge supervisor alongside the backend agent:

```bash
brew install docker                 # colima's boot-time dependency check needs a docker CLI on the Homebrew PATH
bash macos/install-edge-agent.sh
```

It renders `scripts/nexus-paths.sh` and bootstraps `com.nexus.edge`, which runs `scripts/nexus-edge.sh` at login and every 60 s. Each pass, idempotently: starts the container runtime if it is down — colima if installed (waiting a pass if colima is already starting, e.g. under `brew services`), otherwise Docker Desktop (`open -a Docker`, then waits for the daemon; Docker Desktop does not relaunch itself after it quits or crashes) — starts Caddy if its container is gone or restarts it if it is up but not answering TLS on `CADDY_HOST_PORT`, and (re)applies the `tailscale serve` route — switching it to PROXY protocol only once Caddy accepts a PROXY header. It logs only what it fixes, to `~/.nexus/logs/edge.err.log`. Verify with `launchctl print gui/$(id -u)/com.nexus.edge | grep -E 'state|last exit'`. `install-backend-agent.sh` prints a reminder if colima is installed but the edge agent is not, and `macos/uninstall.sh` removes all four agents (`stack`, `menubar`, `backend`, `edge`).

> **Reboot resilience note:** `com.nexus.backend`'s `KeepAlive`/`RunAtLoad` only covers uvicorn — the independently-run Caddy container is Docker Desktop's responsibility, and Docker Desktop does **not** start at login by default. Enable **Docker Desktop → Settings → General → "Start Docker Desktop when you sign in"** (or check the `AutoStart` key in `~/Library/Group Containers/group.com.docker/settings-store.json`), otherwise a reboot leaves the backend healthy but unreachable — Caddy simply never comes back.

### 7. Create your account

```bash
curl -X POST http://localhost:8000/api/auth/create-user \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"YourStr0ng@Password!"}'
```

This endpoint is permanently disabled once any user exists.

### 8. Set up MFA

On your first login, choose your preferred second factor:

- **Authenticator App (TOTP)** — scan the QR code with Google Authenticator, Authy, or 1Password
- **Email Code** — a 6-digit code is sent to your account email each time you log in (requires SMTP)
- **Passkey** — register Face ID, Touch ID, or a hardware security key; no codes to type

#### WebAuthn / Passkey configuration

```yaml
# config.yml
webauthn:
  rp_id: your-machine.tail12345.ts.net         # Must match the hostname in the browser URL bar
  rp_name: Nexus
  origin: https://your-machine.tail12345.ts.net
```

`rp_id` must exactly match the hostname users access the app on. If it doesn't match, WebAuthn registration and authentication will fail.

**Multi-machine deployments:** `config.yml` is shared via git, so it carries the primary host (M1). On any other machine, override the hostname locally in the untracked `.env` — these take precedence over `config.yml`:

```bash
# .env (machine-local)
NEXUS_HOST=your-machine.tail12345.ts.net          # Caddy site address + cert filename (certs/<host>.crt/.key must exist)
RP_ID=your-machine.tail12345.ts.net               # WebAuthn relying-party ID
WEBAUTHN_ORIGIN=https://your-machine.tail12345.ts.net
```

---

## Configuration

### `.env` — secrets (never commit)

| Variable | Required | Description |
|----------|----------|-------------|
| `APP_SECRET` | Yes | Master key for AES-256-GCM TOTP secret encryption (≥ 32 chars) |
| `JWT_SECRET` | Yes | HMAC-SHA256 JWT signing key (≥ 32 chars) |
| `CRYPTO_SALT` | Yes | PBKDF2 salt for key derivation (≥ 16 chars) |
| `NEXUS_HOST` | **Yes** (for Caddy) | This machine's tailnet hostname; Caddy's site address and cert filename (`certs/<NEXUS_HOST>.{crt,key}` must exist). No tracked file carries a default |
| `CADDY_BIND` | No | Host interface Docker publishes the TLS port on (default `127.0.0.1` — tailnet access goes through `tailscale serve`). Use the machine's Tailscale IPv4 to publish directly; never `0.0.0.0` unless a host firewall blocks the LAN |
| `RP_ID` | No | Machine-local WebAuthn relying-party ID; overrides `webauthn.rp_id` in `config.yml` |
| `WEBAUTHN_ORIGIN` | No | Machine-local WebAuthn origin; overrides `webauthn.origin` in `config.yml` |
| `CADDY_HOST_PORT` | No | Host port Caddy is published on (default `8443`, fronted by `tailscale serve --tcp=443`); `443` only makes sense together with `CADDY_BIND` set to the Tailscale IP |
| `DOCKER_WAIT_SECS` | No | How long `start.sh` waits for a daemon it just launched (default `90`); raise it on slow machines |
| `TLS_AUTO_RENEW` | No | `true` to auto-renew the Tailscale cert and restart Caddy (default off; on Linux the backend user must be the Tailscale operator) |
| `TLS_DOMAIN` | No | Cert hostname to renew (falls back to `NEXUS_HOST`, then `webauthn.rp_id`) |
| `TLS_CERT_DIR` | No | Where the cert/key live (default `./certs`); relative paths resolve against the repo root |
| `NEXUS_SETUP_TOKEN` | No | When set, `/api/auth/create-user` (the one-time owner registration) must present the same value in `setup_token`, so whoever reaches a fresh install first on the network cannot claim it. Remove it after the owner account exists |
| `ANTHROPIC_API_KEY` | No | Not read by the backend; forwarded to PTY sessions **only because it is listed in `config.yml` → `session.pass_env`** |
| `DEEPSEEK_API_KEY` | No | Same — listed in `session.pass_env` by default for DeepSeek-aware CLIs |

> **Sessions get an allowlisted environment.** `pty_service.spawn` builds each PTY's environment from a fixed base (`PATH`, `HOME`, `USER`, `SHELL`, `LANG`, `LC_*`, `XDG_*`, `TMPDIR`, `TZ`, `SSH_AUTH_SOCK`) plus the variable *names* in `config.yml` → `session.pass_env`. Nothing else in `.env` (SMTP credentials, setup token, future additions) reaches a session, and the app's own secrets (`APP_SECRET`, `JWT_SECRET`, `CRYPTO_SALT`, `SMTP_PASSWORD`, `NEXUS_SETUP_TOKEN`) are refused even if listed. Anything you *do* list is readable by every shell, agent, or package postinstall script in a session, so keep the list to what CLIs actually need. A new `.env` entry only reaches sessions after a backend restart — the launcher sources `.env` at startup.

### `config.yml` — non-secret runtime config

```yaml
app:
  max_panes: 6
  log_level: INFO
  db_path: ~/.nexus/nexus.db

session:
  idle_timeout_seconds: 86400
  jwt_expire_minutes: 43200     # 30 days — refresh slides it forward while the app is in use
  absolute_max_hours: 720       # force re-login 30 days after the ORIGINAL login, regardless of refreshes —
                                # a hard cap on how long a stolen cookie stays usable. 0 disables the ceiling

recovery:
  enabled: true                 # serialize ring buffers on graceful shutdown; replay after restart
  ttl_hours: 24                 # discard recovery data if the backend was down longer than this

webauthn:
  rp_id: your-machine.tail12345.ts.net
  rp_name: Nexus
  origin: https://your-machine.tail12345.ts.net

presets:
  - name: bash
    command: ["/bin/bash", "-l"]
    description: Login shell
  - name: zsh
    command: ["/bin/zsh", "-l"]
    description: Zsh login shell
  - name: claude
    command: ["claude"]
    description: Claude Code CLI
  - name: python
    command: ["python3"]
    description: Python 3 REPL
```

Secrets must **never** appear in `config.yml`. The config loader rejects any key whose name contains `secret`, `password`, `token`, or `apikey` and raises an error at startup.

---

## Display & Accessibility

Nexus can scale its entire interface — chrome *and* terminal text — for small
phones, high-density displays, or anyone who just wants larger type. The
setting is stored per device and survives reloads and restarts.

### Controls

| Where | Action |
|-------|--------|
| Header | `A−` / `A+` step the zoom; the percentage between them resets to 100% (hidden on mobile, where header space is tight) |
| Keyboard | `Ctrl`/`Cmd` `+` and `Ctrl`/`Cmd` `−` step; `Ctrl`/`Cmd` `0` resets |
| Settings → Display | Interface scale and terminal font size adjusted **independently**, plus a reset |

### Ranges

| Setting | Range | Default |
|---------|-------|---------|
| Interface scale | 80–200% (10% steps) | 100% |
| Terminal font size | 8–28 px (1 px steps) | 14 px desktop, 10 px on touch devices |

The header `A−`/`A+` buttons and the keyboard shortcuts move **both** knobs
together — one notch of scale plus one pixel of font — because scaling only the
chrome or only the terminal leaves half the screen unreadable. Settings →
Display exists for the cases where you want them decoupled (e.g. a large
terminal font with compact chrome).

### How it works

- **Interface scale** sets the `<html>` font size (`16px × scale`). Every
  rem-based Tailwind size in the app inherits from it, so layout, spacing and
  tap targets all scale natively — no CSS transform, so nothing blurs and
  scrolling/hit-testing stay correct.
- **Terminal font size** is applied to xterm.js via `terminal.options.fontSize`.
  xterm measures its own glyph cell and cannot inherit a rem, so it is carried
  as a separate px value. On every change the pane refits and sends the new
  column/row count to the PTY, so full-screen TUIs (Claude Code, vim, htop)
  reflow correctly instead of rendering at the old geometry.
- **Persistence** is a single `nexus.display` key in `localStorage`. Corrupt,
  missing, or out-of-range values fall back to the defaults rather than
  breaking the app, and a write failure (private browsing, quota) degrades to
  "works but does not persist" instead of throwing.
- **Keyboard shortcuts** are captured on `window` in the capture phase and stop
  propagation, so `Ctrl`/`Cmd` `+` never reaches xterm and is never forwarded
  to the PTY as input. Unmodified `+`/`−` and `Alt` combinations are ignored
  and pass through to the shell as normal.

> **Note on the header:** the header wraps to a second row rather than clipping.
> Every control in it is fixed-width, so a non-wrapping row silently hid the
> trailing controls (`Sign out` first) once zoom made them wider than the
> viewport. Wrapping costs a little height at high zoom but keeps every action
> reachable. This is covered by `scripts/tests/test_header_layout.sh`.

---

## API Reference

All API routes are under `/api/`.

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| **Auth** | | | |
| POST | `/api/auth/login` | — | `username`, `password`, `totp_code` (optional first step) |
| POST | `/api/auth/logout` | Cookie | Revokes JWT, clears cookie |
| GET | `/api/auth/me` | Cookie | Returns `{id, username, mfa_method, has_totp, has_passkey, has_email_otp, passkey_count}` |
| POST | `/api/auth/create-user` | — (+ `setup_token` if `NEXUS_SETUP_TOKEN` is set) | Owner registration (disabled after first user; serialized) |
| POST | `/api/auth/setup-mfa` | Form password | Choose TOTP or email_otp (first-time only) |
| POST | `/api/auth/switch-mfa` | Form password | Select an already-**enrolled** factor as default (audited + e-mailed); 409 if not enrolled |
| POST | `/api/auth/change-password` | Cookie + step-up | Rotate password; evicts every other session |
| PATCH | `/api/auth/change-email` | Cookie + step-up | Change account e-mail; notifies old and new address |
| DELETE | `/api/auth/account` | Cookie + step-up | Delete account |
| POST | `/api/auth/setup-totp` | Cookie + step-up | Enrol/replace authenticator app |
| POST | `/api/auth/email-otp/enable` | Cookie + step-up | Enrol e-mail codes as a factor (sends a test code) |
| POST | `/api/auth/email-otp/disable` | Cookie + step-up | Stop accepting e-mail codes (409 if it is the only factor) |
| GET | `/api/auth/step-up/methods` | Cookie | Factors this session can step up with |
| POST | `/api/auth/step-up/email/send` | Cookie | Send an e-mail code for step-up |
| POST | `/api/auth/step-up/passkey/begin` | Cookie | Assertion options for passkey step-up |
| POST | `/api/auth/step-up` | Cookie | `{method, code?, credential?}` — verify a factor, re-issue cookie with fresh `mfa_time` |
| POST | `/api/auth/resend-otp` | Form password | Resend email OTP code |
| POST | `/api/auth/recovery/request` | — | Send MFA reset link |
| POST | `/api/auth/recovery/reset` | — | Consume recovery token, clear MFA |
| POST | `/api/auth/refresh` | Cookie | Re-issue JWT (called every 30 min by frontend) |
| GET | `/api/auth/ws-token` | Cookie | Single-use 60-second WS auth token |
| **Passkey / WebAuthn** | | | |
| POST | `/api/auth/passkey/setup/begin` | Form password | Begin first-time passkey registration |
| POST | `/api/auth/passkey/setup/complete` | Form password | Complete passkey registration |
| POST | `/api/auth/passkey/authenticate/begin` | — | Return assertion options |
| POST | `/api/auth/passkey/authenticate/complete` | — | Verify assertion, issue cookie |
| POST | `/api/auth/passkey/login/begin` | — | Passwordless login — no username required |
| POST | `/api/auth/passkey/login/complete` | — | Verify passwordless assertion |
| POST | `/api/auth/passkey/register/begin` | Cookie + step-up | Add an additional passkey |
| POST | `/api/auth/passkey/register/complete` | Cookie + step-up | Complete adding a new passkey |
| GET | `/api/auth/passkey/credentials` | Cookie | List registered passkeys |
| DELETE | `/api/auth/passkey/credentials/{id}` | Cookie + step-up | Remove a passkey (409 if it is the last factor) |
| **Sessions** | | | |
| GET | `/api/sessions` | Cookie | List all sessions |
| POST | `/api/sessions` | Cookie | Create a session (spawns PTY) |
| DELETE | `/api/sessions/{id}` | Cookie | Stop and delete a session |
| POST | `/api/sessions/{id}/restart` | Cookie | Restart a stopped session |
| PATCH | `/api/sessions/{id}/resize` | Cookie | Resize terminal |
| WS | `/ws/session/{id}` | WS token in `Sec-WebSocket-Protocol: nexus-auth, <token>` (query-string tokens are no longer accepted); `Origin` must be ours | Bidirectional PTY I/O |
| **Orchestration** | | | |
| GET | `/api/orchestration/sessions/states` | Cookie | Classified state for all running sessions |
| GET | `/api/orchestration/sessions/{id}/state` | Cookie | State + idle seconds |
| GET | `/api/orchestration/sessions/{id}/buffer` | Cookie | Last N lines of terminal output |
| POST | `/api/orchestration/sessions/{id}/input` | Cookie | Send keystrokes |
| **Workspaces** | | | |
| GET/POST | `/api/workspaces` | Cookie | List / create |
| PATCH/DELETE | `/api/workspaces/{id}` | Cookie | Update / delete |
| **Pages** | | | |
| GET/POST | `/api/pages` | Cookie | List / create |
| PATCH/DELETE | `/api/pages/{id}` | Cookie | Update / delete |
| **Monitoring** | | | |
| GET | `/api/health` | — | `{"status"}` only for remote callers; database/watchdog/PTY detail, uptime and version are returned only when the resolved client IP is loopback (local probes) |
| GET | `/api/metrics` | Cookie | Prometheus-format counters and gauges |

### WebSocket frames (JSON)

**Client → server:**

| Type | Fields | Description |
|------|--------|-------------|
| `input` | `data: string` | Raw keystrokes to write to PTY |
| `resize` | `cols: number, rows: number` | Terminal resize |
| `ping` | — | Keepalive |

**Server → client:**

| Type | Fields | Description |
|------|--------|-------------|
| `output` | `data: string` | Base64-encoded PTY bytes |
| `pong` | — | Reply to ping |
| `session_dead` | `reason: string` | Process exited |
| `error` | `message: string` | Protocol error |

---

## wctl.py — Orchestration CLI

Zero-dependency Python CLI for programmatic session control. Wraps the `/api/orchestration/*` endpoints.

```bash
python3 wctl.py --url https://your-host.ts.net --cookie <value of the __Host-access_token cookie> <subcommand>
```

| Command | Description |
|---------|-------------|
| `sessions` | List all sessions |
| `states` | Classify state of all running sessions |
| `state SESSION_ID` | State + idle seconds for one session |
| `buffer SESSION_ID [--lines N]` | Last N lines of terminal output (default 100) |
| `send SESSION_ID TEXT` | Send keystrokes — include `\n` for Enter |
| `wait SESSION_ID STATE [--timeout N]` | Poll until session reaches target state |
| `broadcast TEXT` | Send text to every WAITING session at once |

Valid states: `WORKING`, `WAITING`, `ASKING`, `BUSY`.

### Example — unblock all waiting agents

```bash
URL="https://nexus.tail12345.ts.net"
COOKIE="eyJhbGci..."

python3 wctl.py --url $URL --cookie $COOKIE states
python3 wctl.py --url $URL --cookie $COOKIE broadcast "y\n"
```

### Example — scripted pipeline

```bash
# Wait for Claude to finish, send next prompt, read output
python3 wctl.py --url $URL --cookie $COOKIE wait $SESSION_ID WAITING --timeout 300
python3 wctl.py --url $URL --cookie $COOKIE send $SESSION_ID "Run the tests and report\n"
python3 wctl.py --url $URL --cookie $COOKIE wait $SESSION_ID WAITING --timeout 120
python3 wctl.py --url $URL --cookie $COOKIE buffer $SESSION_ID --lines 200
```

---

## Running Parallel Claude Code Agents (Mastermind)

The most powerful use case for Nexus is coordinating multiple Claude Code sessions from a single browser tab.

1. **Open 2–6 sessions** using the `Claude Code` preset. Give them descriptive names (`agent-api`, `agent-tests`, etc.)
2. **Assign work** — type a prompt into each session's terminal
3. **Watch the Orchestrator panel** — it shows WORKING / WAITING / ASKING state in real time
4. **Unblock agents** — when sessions hit a confirmation prompt (ASKING), use "Send to all WAITING" or `wctl.py broadcast "y\n"`
5. **Activate Mastermind** — click "Copy /mastermind Command" in the Orchestrator panel and paste it into a Claude Code session. It reads every session's state and buffer, decides what to type, and reschedules itself every 3 minutes via `CronCreate` — fully autonomous from that point
6. **Monitor with Priority layout** — enable auto-promote (▶) so the most recently active session always gets the large primary pane

---

## Troubleshooting

### App won't start

**Missing secrets**
```
KeyError: 'APP_SECRET'
```
Make sure `.env` exists and is sourced: `source .env`

**Broken venv interpreter**
```
python: posix_spawn: .../Python.framework/Versions/3.14/Resources/Python.app/... : Undefined error: 0
```
A venv keeps an absolute path to the interpreter that created it, so upgrading or
relocating that Python (a Homebrew bump, say) leaves `backend/.venv` pointing at a
binary that no longer exists. Nothing inside the venv is salvageable — rebuild it
against any Python 3.11+:

```bash
rm -rf backend/.venv
python3 -m venv backend/.venv                                   # or an explicit 3.12/3.13 binary
backend/.venv/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt
backend/.venv/bin/python -m pytest -q                           # confirm before relaunching
```

Verify the base interpreter itself works first (`python3 -V`) — if that errors the
same way, the venv is a symptom and the Python install is the problem.

**Port 8000 in use**

`start.sh` probes `/api/health` before launching uvicorn. If a healthy Nexus
already holds the port it reports that and exits `0` — re-running the script is a
no-op, not a failure. It stops with an error only when the port is held by
something that does not answer the health check. Identify that process, and kill
it only if it isn't the live app:

```bash
lsof -nP -iTCP:8000 -sTCP:LISTEN
curl -s http://127.0.0.1:8000/api/health     # healthy? Caddy is already serving it
lsof -ti:8000 | xargs kill
```

**Docker daemon unreachable**
```
unable to get image 'caddy:2.8-alpine': failed to connect to the docker API at
unix:///Users/<you>/.colima/default/docker.sock ... no such file or directory
```
The Docker context points at a runtime that isn't running — neither colima nor
Docker Desktop survives a reboot. `start.sh` starts whichever is installed
(colima first, then Docker Desktop on macOS) and waits up to `DOCKER_WAIT_SECS`
for the socket, because `open -a Docker` returns long before the daemon accepts
connections. To do it by hand:

```bash
colima status && colima start      # colima
open -a Docker                     # Docker Desktop (macOS)
sudo systemctl start docker        # Linux
docker context ls                  # confirm the active context's socket path
```

On Linux `start.sh` does not start the daemon for you — it prints the
`systemctl` command rather than assume `sudo`.

Caddy terminates TLS, so while the daemon is down the app is unreachable over
HTTPS even though the backend itself may be running fine on `127.0.0.1:8000`.

**Docker Desktop runs but there's no socket** — If `docker desktop start` says it's
already running while `docker context ls` points at a `docker.sock` that doesn't
exist, Docker Desktop is likely blocked on a GUI dialog:

```
Docker Desktop requires privileged access to configure privileged port mapping
```

It needs the admin password typed **on that machine's screen** — SSH can't clear
it. This is triggered by binding privileged port 443; setting `CADDY_HOST_PORT=8443`
plus `tailscale serve --tcp=443 tcp://localhost:8443` avoids the prompt entirely.
Check for it with `pgrep -fl osascript`.

**Database migration error**
```bash
cd backend && DB_PATH=~/.nexus/nexus.db alembic upgrade head
```

---

### Can't log in

**"Account locked"** — 5 failed password/OTP attempts trigger a 15-minute lockout of password sign-in. Wait and try again, or sign in with a passkey (passkey sign-in and already-signed-in devices are not affected by the lock).

**"TOTP code invalid"** — Check your device clock is synced (`date` on the server vs. your phone). TOTP requires clocks within ~30 seconds.

**Email code not arriving** — Check spam. Verify SMTP in `.env`. Click "Resend code" (rate-limited to 3/min). Code is valid 10 minutes.

**Passkey fails with "Passkey verification failed"** — `rp_id` in `config.yml` must exactly match the hostname in the browser address bar. Update and restart the backend. Credentials registered against a different hostname cannot be reused — re-register.

**Passkey "No passkeys registered"**
```bash
sqlite3 ~/.nexus/nexus.db "UPDATE users SET mfa_method = NULL WHERE username = 'your@email.com';"
```

**Lost authenticator app** — Use the "Lost access to authenticator?" link on the TOTP login step to receive a reset email (requires SMTP). Or via CLI:
```bash
curl -X POST http://localhost:8000/api/auth/bootstrap-totp \
  -d "username=your@email.com&password=YourPassword"
```

**Switch MFA method via database**
```bash
sqlite3 ~/.nexus/nexus.db "UPDATE users SET mfa_method = NULL, encrypted_totp_secret = NULL WHERE username = 'your@email.com';"
```

---

### Session issues

**Session shows "stopped" immediately** — The preset command failed to spawn. Check `config.yml` — the command must exist on the host. For `claude`, run `which claude`.

**Terminal output jumbled** — PTY column width mismatch. Resize the browser window to trigger a fresh resize event, or delete and recreate the session.

**WebSocket disconnects** — Caddy must have `flush_interval -1` and `read_timeout 0` on the `/ws/*` route. Check your Caddyfile. If disconnected from backgrounding, the terminal reconnects and replays output automatically on return.

**"Maximum sessions reached"** — Delete a stopped session to free a slot, or increase `max_panes` in `config.yml`.

---

### TLS / HTTPS

**Browser refuses to connect** — Run `tailscale cert` and copy the cert + key into `certs/`. Tailscale `.ts.net` domains require HTTPS (HSTS preloaded).

**Tailscale unreachable — the network is blocking it.** On a managed or corporate
network, Tailscale may be blocked by hostname rather than by port, which looks like a
Tailscale bug but isn't. The signature is a TCP connection that succeeds and is then
reset during the TLS handshake:

```bash
nc -z controlplane.tailscale.com 443      # succeeds — not a port or route block
curl -sS https://controlplane.tailscale.com/health
#   curl: (35) Recv failure: Connection reset by peer
curl -sS -o /dev/null -w '%{http_code}\n' https://github.com/     # 200 — egress is fine
```

If the control plane, `login`, and `derp*` hosts all reset while unrelated HTTPS
succeeds, a middlebox is matching on SNI. Nothing client-side fixes this: a
userspace `tailscaled` (no root needed) and a Tailscale container both fail the same
way, because neither can reach the control plane or fall back to a DERP relay. The
machine cannot join the tailnet, so `tailscale cert`, `tailscale serve`, and every
`*.ts.net` hostname are unavailable — ask whoever manages the network for a
sanctioned route. To run Nexus anyway, use the
[localhost-only mode](#running-without-docker-caddy-or-tailscale), which needs
neither Tailscale nor Docker.

**Certificate expired** — Renew with `tailscale cert <hostname>`, copy to `certs/`, then `docker compose restart caddy`. Check the dates on the installed cert with:

```bash
openssl x509 -in certs/<hostname>.crt -noout -dates
```

To prevent recurrence set `TLS_AUTO_RENEW=true` in `.env` (see [Renew certificates](#d-renew-certificates)); the background task is **off by default**. Confirm it started by looking for this in `~/.nexus/logs/backend.out.log`:

```
INFO app.main TLS auto-renewal started for <host> (certs in <dir>)
```

If instead you see `TLS_AUTO_RENEW is set but no cert hostname could be determined`, set `TLS_DOMAIN` explicitly. If neither line appears, the flag isn't reaching the backend — the launchd job sources `.env` from the repo root, so check it's set there and restart with `launchctl kickstart -k gui/$(id -u)/com.nexus.backend`.

---

## Database Schema

Managed by Alembic (9 migrations in `backend/alembic/versions/`).

| Table | Purpose |
|-------|---------|
| `users` | Credentials, encrypted TOTP secret (AES-GCM), `mfa_method`, lockout state, `tokens_valid_after` (per-user token cutoff) |
| `sessions` | Session metadata: name, preset, status, cols/rows, workspace_id |
| `ws_tokens` | Single-use WS auth tokens |
| `revoked_tokens` | Logout-revoked JWT JTIs |
| `audit_log` | Append-only auth and session event log |
| `email_otp_codes` | Pending email OTP codes: bcrypt-hashed, 10-min TTL, single-use |
| `account_recovery_tokens` | MFA reset tokens: SHA-256-hashed, 15-min TTL |
| `passkey_credentials` | WebAuthn/FIDO2 credentials: public key, sign count, transports |
| `webauthn_challenges` | Ephemeral challenge bytes (120-second TTL, single-use) |
| `workspaces` | Named, color-coded session groups |
| `pages` | Embedded HTTPS pages (iframe tabs) |

---

## Security

See also [`SECURITY.md`](SECURITY.md) for the threat model, operator responsibilities and how to report a vulnerability. CI runs `pip-audit`, `npm audit` and `bandit` on every push.

### Authentication flow

1. Register with email + password via `/api/auth/create-user`
2. Choose MFA method (TOTP, Email OTP, or Passkey)
3. On subsequent logins: POST credentials → server returns `needs_totp`/`needs_email_otp`/`needs_passkey` plus `available_methods[]`; if 2+ methods are registered, an Okta-style card picker is shown
4. For passkey: browser prompts platform authenticator → assertion verified server-side
5. For passwordless: `/passkey/login/begin` (no username) → browser presents any registered passkey → server identifies user from `credential_id`
6. On success: httpOnly/Secure/SameSite=Strict JWT cookie set
7. WebSocket connections require a separate single-use token from `/api/auth/ws-token`

### Hardening summary

| Category | Detail |
|----------|--------|
| Password hashing | bcrypt (12 rounds) on SHA-256 digest (avoids 72-byte truncation) |
| TOTP encryption | AES-256-GCM; key via PBKDF2-HMAC-SHA256 (600,000 rounds); nonce + AAD per record |
| Timing attacks | Unknown usernames always run bcrypt; `hmac.compare_digest` on verify result |
| Rate limiting | slowapi: 10 login/min, 5/min TOTP setup and registration, 30/min refresh, 3/hour recovery |
| Account lockout | 5 failed password/TOTP/email-OTP attempts → 15-minute lockout of the credential endpoints (`/login`, `/setup-mfa`, `/switch-mfa`, `/resend-otp`, `/bootstrap-totp`). Deliberately **not** enforced on already-issued tokens or on passkey assertions: a passkey cannot be guessed, and enforcing the lock there let anyone who knew the owner's email evict the owner's live sessions with five bad passwords |
| JWT revocation | Logout inserts JTI into `revoked_tokens`; password change, email change, and MFA recovery stamp `users.tokens_valid_after`, rejecting **every** token issued earlier (evicts sessions on other devices, not just the current cookie) |
| MFA integrity | Switching to an MFA method never provisions a *new* factor from a password-only request — `/switch-mfa` only selects among already-**enrolled** factors (passkey credentials, a TOTP secret, or `email_otp_enrolled = 1`), writes an `MFA_METHOD_CHANGED` audit row and e-mails the owner; `/bootstrap-totp` refuses once any MFA is configured. E-mail codes are never implied by the password: they must be enrolled at first setup or from Settings with step-up |
| Step-up authentication | The JWT carries `mfa_time` (last second-factor verification; set at login, advanced only by `/api/auth/step-up`, preserved across `/refresh`). `require_recent_mfa` rejects account-changing requests whose `mfa_time` is older than 300 s with `403 {code: "step_up_required", methods: [...]}`; the client re-verifies any enrolled factor and retries. Guards password/e-mail change, account deletion, TOTP enrolment, passkey add/remove and the e-mail-code toggle. Failed TOTP/e-mail step-ups count toward the login lockout |
| Last-factor guard | Removing the last passkey or disabling e-mail codes is refused (409) unless another factor remains, so an account can never silently drop to password-only |
| Owner registration | `create-user` runs count-then-insert under a lock (one owner even under concurrent requests) and honours `NEXUS_SETUP_TOKEN` when set |
| Secret isolation | Spawned PTY sessions receive an **allowlisted** environment (base shell vars + `session.pass_env` names from `config.yml`); the app's own secrets are never forwarded. **Sessions still run as the Nexus OS user**, so they can read any file that user can — keep `.env` and `~/.nexus/nexus.db` at mode `0600` (the backend warns at startup if they are not). The security boundary is authentication, not process isolation |
| Network exposure | Backend binds `127.0.0.1:8000`; Caddy is published on `127.0.0.1:8443` and reached only through `tailscale serve` (tailnet), never the LAN. `/api/health` returns only `{"status"}` to non-loopback callers |
| Terminal input limits | Each WebSocket input frame is capped at 256,000 characters (one paste) and each session at 512,000 characters per second (stops a runaway client without dropping human-sized pastes). A refused frame is reported back to the terminal as an error line — input is never dropped silently |
| Single-use tokens | WebAuthn challenges and email OTP codes are consumed with an atomic `UPDATE … WHERE used=0 RETURNING`, closing the read-then-update replay race |
| Rate-limit IP trust | Forwarded-IP headers (`X-Real-IP`/`X-Forwarded-For`) are honored only when the direct peer is the local Caddy proxy (loopback or an RFC 1918 Docker bridge range — explicitly *not* the Tailscale 100.64/10 range); otherwise the limiter keys on the real peer so headers can't be spoofed to bypass limits. Audit rows use the same resolved client IP, so they record the tailnet address rather than the proxy |
| Cross-site requests | Second CSRF layer on top of `SameSite=Strict`: `OriginCheckMiddleware` rejects any POST/PATCH/DELETE with `Sec-Fetch-Site: cross-site`, an opaque (`null`) Origin, or an `Origin` that is neither the configured WebAuthn origin nor the request's own Host. Requests without an Origin header (curl, `wctl.py`) pass and still need the cookie. The WebSocket handshake applies the same check (close code 4403), so a foreign page cannot open a terminal socket even with a token |
| Input after a session ends | When a session is killed, restarted or deleted, every open terminal socket for it is closed with code 4409 (which the client retries, so a restarted session simply re-attaches) and later input is refused. Writes are checked against the live process under a per-session lock, and the PTY fd is only closed once the process is reaped, so keystrokes from a stale tab can never land on a reused file descriptor |
| Viewer cap | At most 5 concurrent sockets per session. A 6th is refused with close code 4429 before it is registered anywhere (no leaked socket record or metric), and the client shows the reason instead of retrying |
| Real client IPs | `tailscale serve --proxy-protocol=2` + Caddy's `proxy_protocol` listener wrapper carry the tailnet client address through to `X-Real-IP`, so per-IP rate limits and audit rows are per client rather than one shared bucket for everyone (see [5a](#5a-tailnet-only-exposure-caddy-on-loopback--tailscale-serve-the-default)) |
| WS token security | Single-use, 60-second TTL, bound to a specific session ID, atomic consume |
| TOTP replay | Used codes recorded; reuse within 90 s rejected |
| Security headers | CSP, HSTS with `preload`, X-Frame-Options, X-Content-Type-Options, Referrer-Policy |
| Passkey | `userVerification=REQUIRED`; sign count validated (clone detection); `rp_id` never derived from request headers |
| CORS | `allow_origins=[]` — no cross-origin requests permitted |
| Absolute session timeout | `auth_time` claim (set at login, preserved across `/refresh`) is compared against `session.absolute_max_hours` in `get_current_user`. **Default 720 h (30 days)** from the original login, regardless of refreshes; the JWT/cookie TTL is 30 days and slides on refresh. Set `absolute_max_hours: 0` to disable the ceiling |
| Cookie hardening | `__Host-access_token`: the `__Host-` prefix makes browsers refuse the cookie unless it is `Secure`, has no `Domain` and `Path=/`, so no subdomain or `http://` origin can plant or override it. JWTs must carry `exp`, `iat`, `sub`, `jti` (and `session_id` for WS tokens) or they are rejected outright. `/logout` always clears the cookie, even when the token is already dead |

### Threat model

| Threat | Mitigation |
|--------|-----------|
| Stolen cookie | httpOnly + Secure + SameSite=Strict + `__Host-` prefix; revocation on logout; `tokens_valid_after` eviction on password/email change or recovery; 30-day absolute ceiling from the original login (`session.absolute_max_hours`) |
| Stolen cookie **plus** password | Step-up: changing e-mail/password/passkeys/authenticators or deleting the account needs a second factor verified within 5 minutes; e-mail changes notify the old address; MFA switching only selects enrolled factors and is audited + e-mailed |
| Brute force | Rate limiting + account lockout on guessable factors (password, TOTP, e-mail code) — including step-up attempts |
| TOTP replay | Codes recorded with timestamp; reuse within 90 s rejected |
| JWT forgery | HS256 with ≥ 32-byte secret; PyJWT validates `exp`, `iat` |
| WS session hijack | Single-use tokens; 60-second TTL; atomic consume; token only in the subprotocol header (never the URL); handshake `Origin` must be ours |
| CSRF (typing into a shell from another site) | `SameSite=Strict` cookie **and** `OriginCheckMiddleware` (`Sec-Fetch-Site` / `Origin` validation) on every state-changing request |
| Passkey cloning | Sign count validated; backwards counter → failure |
| Passkey phishing | `rp_id` binds credential to exact hostname |
| Clickjacking | `frame-ancestors 'none'` + `X-Frame-Options: DENY` |
| XSS via terminal | xterm.js renders ANSI, not HTML; strict CSP blocks inline scripts |
| Direct port exposure | Backend binds `127.0.0.1:8000`; Caddy binds `127.0.0.1:8443`; only `tailscale serve` (tailnet peers) reaches the TLS port — LAN/Wi-Fi peers cannot |
| Session process reading secrets | Allowlisted child environment; `.env`/DB kept `0600` with a startup warning; the app's signing/encryption secrets are never forwarded |

### Pre-production checklist

- [ ] Generate unique `APP_SECRET`, `JWT_SECRET`, `CRYPTO_SALT` — never reuse across installs
- [ ] Confirm `.env` is in `.gitignore` and never committed; `chmod 600 .env` (session shells run as the same user)
- [ ] Keep machine-local Claude Code files out of git: `.claude/settings.local.json` (per-machine permissions) and `.claude/sessions/` (session handoffs) are gitignored — shared `.claude/settings.json` and `.claude/commands/` stay tracked
- [ ] Access via Tailscale only: keep `CADDY_BIND=127.0.0.1` + `tailscale serve`, confirm `tailscale funnel` is off, and verify the TLS port is unreachable from the LAN
- [ ] Set `NEXUS_HOST`, `RP_ID`, `WEBAUTHN_ORIGIN` in `.env` (never in tracked files); optionally `NEXUS_SETUP_TOKEN` until the owner account exists
- [ ] Provision TLS cert and configure Caddy for HTTPS
- [ ] Create your user account and set up MFA
- [ ] Verify `127.0.0.1:8000` is not publicly routable: `ss -tlnp | grep 8000`
- [ ] Back up `~/.nexus/nexus.db` regularly

---

## Development

### Backend

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

export APP_SECRET="dev-secret-at-least-32-characters-long"
export JWT_SECRET="dev-jwt-secret-at-least-32-chars-long"
export CRYPTO_SALT="dev-salt-16chars"
export CONFIG_PATH="../config.yml"

uvicorn app.main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev     # Vite dev server on :5173, proxies /api and /ws to :8000
npm run build   # Production build → dist/
```

### Tests

```bash
# Backend
cd backend && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest --cov=app --cov-report=term-missing

# Frontend
cd frontend
npm test

# Header layout regression check (needs a real browser — jsdom has no layout
# engine). Reads the live header classes from TerminalPage.tsx and asserts the
# trailing controls stay on-screen at up to 200% zoom on a 320px viewport.
# Skips cleanly if Chrome or frontend/dist is missing; CHROME_BIN overrides the
# browser path.
cd frontend && npm run build && cd ..
./scripts/tests/test_header_layout.sh

# Shell helper library
./scripts/tests/test_nexus_lib.sh
```

Both suites run on every push via GitHub Actions (`.github/workflows/test.yml`).

### Project layout

```
nexus/
├── Caddyfile                  # Caddy reverse proxy config
├── config.yml                 # Non-secret runtime config
├── docker-compose.yml         # Caddy container
├── start.sh                   # One-command start script
├── wctl.py                    # Orchestration CLI
├── docs/                      # Screenshots and documentation assets
├── scripts/
│   └── tests/                 # Shell tests + headless-browser header layout check
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI app, lifespan, middleware
│   │   ├── config.py          # Pydantic settings (YAML + env)
│   │   ├── crypto.py          # bcrypt, AES-GCM, PBKDF2
│   │   ├── database.py        # aiosqlite wrapper
│   │   ├── dependencies.py    # get_current_user (JWT + revocation + absolute ceiling); COOKIE_NAME
│   │   ├── routers/
│   │   │   ├── auth.py        # Login, MFA setup/switch, TOTP, email OTP, recovery
│   │   │   ├── passkey.py     # WebAuthn/FIDO2 registration and authentication
│   │   │   ├── sessions.py    # Session CRUD + restart/resize
│   │   │   ├── ws.py          # WebSocket PTY proxy
│   │   │   ├── orchestration.py
│   │   │   ├── workspaces.py
│   │   │   └── pages.py
│   │   └── services/
│   │       ├── pty_broadcaster.py   # Single PTY reader → N subscriber queues
│   │       ├── pty_service.py       # os.openpty + subprocess management
│   │       ├── terminal_classifier.py # WORKING/WAITING/ASKING/BUSY detection
│   │       ├── token_service.py     # JWT (PyJWT)
│   │       └── tls_renewal.py       # Auto Tailscale cert renewal
│   └── alembic/versions/      # 9 schema migrations
└── frontend/src/
    ├── components/
    │   ├── auth/              # LoginForm (multi-step MFA), TotpSetupModal
    │   ├── terminal/          # TerminalPane, TerminalGrid (grid + focus), PriorityLayout, SessionTabBar, MobileKeybar
    │   └── ui/                # SessionList, OrchestratorPanel, PageList, HelpModal,
    │                          #   SettingsPanel, DisplayScaleControls
    ├── hooks/                 # useAuth, useTerminalSocket, useDisplayScale, …
    ├── pages/                 # LoginPage, TerminalPage, RecoveryPage
    └── store/                 # Zustand: authStore, sessionStore, displayStore
```

---

## Stack

| Layer | Technology |
|-------|-----------|
| Backend | FastAPI 0.111 · Python 3.11+ |
| Database | aiosqlite 0.20 · Alembic 1.13 (SQLite) |
| Auth | PyJWT 2.8 · bcrypt 4.2 · pyotp 2.9 · py-webauthn 2.0 |
| Passkey (browser) | @simplewebauthn/browser |
| Encryption | cryptography 43 (AES-256-GCM) |
| Rate limiting | slowapi 0.1.9 |
| PTY | `os.openpty` + `subprocess.Popen` (stdlib) |
| Frontend | React 18 · Vite 5 · TypeScript |
| Terminal emulator | xterm.js v5 + FitAddon |
| Styling | Tailwind CSS 3 |
| State | Zustand |
| Reverse proxy | Caddy 2.8 |
| HTTPS | Tailscale cert (Let's Encrypt via `.ts.net`) |

---

## License

[MIT](LICENSE) — Copyright (c) 2026 Scott Soward
