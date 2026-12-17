import asyncio
import base64
import json
import logging
import os
import re
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

from app.database import db
from app.services import pty_service, pty_broadcaster, metrics
from app.services.rate_limiter import rate_limiter
from app.services.session_service import get_session, mark_active, update_session_status
from app.services.token_service import decode_ws_token
from app.models.session import SessionStatus
from app.limiter import _real_ip

logger = logging.getLogger(__name__)
router = APIRouter(tags=["websocket"])

_active_websockets: set[WebSocket] = set()


def get_active_websockets() -> set[WebSocket]:
    return set(_active_websockets)

PING_INTERVAL = 20
PONG_TIMEOUT = 30
OUTPUT_QUEUE_MAX = 500

# Close code when the backend kills, restarts or deletes the session under an
# open socket. Deliberately NOT one of the client's no-retry codes (4401/4404/
# 4410): the client reconnects and the handshake then reports the real state —
# a restarted session re-attaches, a deleted one gets 4404, a stopped one 4410.
CLOSE_DETACHED = 4409
# More than MAX_SUBSCRIBERS_PER_SESSION tabs/devices on one session.
CLOSE_TOO_MANY_VIEWERS = 4429
# Backend shutting down for a restart; the client retries and the session is
# recovered (recovery.enabled) on the next attach.
CLOSE_SERVER_RESTART = 1012

# Private-mode SET sequences that make the terminal emit input on their own
# (mouse position/button reports, focus in/out). A full-screen TUI (Claude Code,
# vim…) enables these and disables them on exit — but the disabling RESET can be
# evicted from the replay window, or never sent if the TUI was killed during a
# restart. Replaying just the SET then leaves the client reporting every mouse
# move as keystrokes to a plain shell ("bash: 35;50M: command not found" floods).
_MOUSE_MODE_SETS = (b"\x1b[?1000h", b"\x1b[?1002h", b"\x1b[?1003h", b"\x1b[?1006h")
# Reset every mouse tracking + focus-reporting mode. A live TUI re-enables what it
# needs on its next repaint (alt-screen sessions take the SIGWINCH path, not this).
_MOUSE_MODE_RESETS = b"\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?1015l\x1b[?1004l"


def _neutralize_stale_input_modes(buffer_data: bytes) -> bytes:
    """Append mouse/focus-reporting RESETs if the replayed scrollback turns them on.

    Only acts when a SET is actually present in the bytes being replayed — a
    session that never touched mouse mode is left untouched. Appending a RESET
    for a mode already balanced by a later RESET in the buffer is a harmless no-op.
    """
    if any(seq in buffer_data for seq in _MOUSE_MODE_SETS):
        return buffer_data + _MOUSE_MODE_RESETS
    return buffer_data


async def _validate_ws_token(token: str, session_id: str) -> int | None:
    payload = decode_ws_token(token)
    if not payload:
        return None
    jti = payload.get("jti")
    if not jti or payload.get("session_id") != session_id:
        return None

    # Atomic consume: UPDATE … WHERE used=0 RETURNING guarantees only one
    # concurrent caller succeeds, closing the SELECT-then-UPDATE race window.
    row = await db.fetchone(
        "UPDATE ws_tokens SET used = 1 WHERE jti = ? AND used = 0 RETURNING user_id, expires_at",
        (jti,),
        commit=True,
    )
    if not row:
        return None

    expires_at = datetime.fromisoformat(row["expires_at"])
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires_at:
        return None
    return row["user_id"]


@router.websocket("/ws/session/{session_id}")
async def terminal_ws(websocket: WebSocket, session_id: str):
    if not _UUID_RE.match(session_id):
        await websocket.close(code=4400, reason="Invalid session ID")
        return

    # Cross-site WebSocket hijacking defence: a page on another origin must not
    # be able to open a terminal socket, even with a token. Browsers always send
    # Origin on WebSocket upgrades; non-browser clients (no Origin) pass through.
    from app.middleware.origin_check import origin_rejection
    if origin_rejection(websocket.headers):
        await websocket.close(code=4403, reason="Origin not allowed")
        return

    # HIGH-3: The auth token travels in the Sec-WebSocket-Protocol header so it
    # never appears in the URL (browser history, proxy/uvicorn access logs,
    # Referrer headers). The browser sends `Sec-WebSocket-Protocol: nexus-auth,
    # <token>` when the frontend passes `new WebSocket(url, ['nexus-auth', token])`.
    # The former `?token=` query fallback is gone: it leaked tokens into logs.
    token = ""
    subprotocol_header = websocket.headers.get("sec-websocket-protocol", "")
    if subprotocol_header.startswith("nexus-auth, "):
        token = subprotocol_header.split(", ", 1)[1]

    user_id = await _validate_ws_token(token, session_id) if token else None
    if user_id is None:
        await websocket.close(code=4401, reason="Unauthorized")
        return

    session = await get_session(session_id, user_id)
    if session is None:
        await websocket.close(code=4404, reason="Session not found")
        return

    # If the session is stopped (process exited before), reject
    if session.status == SessionStatus.STOPPED or session.status == SessionStatus.ERROR:
        await websocket.close(code=4410, reason="Session stopped — restart it first")
        return

    # Recovery: re-spawn PTY on first WS connect after restart
    if session.status == SessionStatus.RECOVERY_PENDING:
        try:
            from app.services.recovery import get_recovery_data
            from app.services.session_service import recover_session
            recovery_data = get_recovery_data()
            session = await recover_session(session_id, user_id, recovery_data)
            logger.info("Recovered session %s", session_id[:8])
        except Exception as e:
            logger.warning("Recovery failed for session %s: %s", session_id[:8], e)
            await update_session_status(session_id, SessionStatus.STOPPED)
            await websocket.close(code=4410, reason="Recovery failed — restart manually")
            return

    # Get (or lazily re-attach) the PTY fd
    master_fd = pty_service.get_fd(session_id)
    if master_fd is None:
        await update_session_status(session_id, SessionStatus.STOPPED)
        await websocket.close(code=4410, reason="Session process not attached — restart it")
        return

    # Subscribe to the shared broadcaster — one PTY reader serves all connected tabs.
    # Subscribe BEFORE accepting, so a connection over the per-session viewer cap
    # is refused before it is registered anywhere, and BEFORE handling replay so
    # the alt-screen repaint we trigger below is captured by this connection's
    # queue rather than lost before the writer starts.
    accept_subprotocol = "nexus-auth" if subprotocol_header.startswith("nexus-auth, ") else None
    try:
        output_queue = pty_broadcaster.subscribe(session_id)
    except RuntimeError:
        # Accept, then close: a close before accept reaches the browser as a bare
        # 1006, and the client needs this code to stop retrying.
        await websocket.accept(subprotocol=accept_subprotocol)
        await websocket.close(code=CLOSE_TOO_MANY_VIEWERS, reason="Too many viewers for this session")
        return
    except KeyError:
        await update_session_status(session_id, SessionStatus.STOPPED)
        await websocket.close(code=4410, reason="Session process not attached — restart it")
        return

    # Everything after a successful subscribe runs under this try, so a failure
    # anywhere (accept, replay send, the live loop) still unsubscribes and
    # unwinds the connection metrics/registry exactly once.
    accepted = False
    try:
        # Echo `nexus-auth` subprotocol so the browser doesn't reject the handshake
        await websocket.accept(subprotocol=accept_subprotocol)
        accepted = True
        _active_websockets.add(websocket)
        metrics.ws_connections_total.inc()
        metrics.ws_connections_active.inc()

        try:
            await db.execute(
                "INSERT INTO audit_log (user_id, action, detail, ip_address) VALUES (?, ?, ?, ?)",
                (user_id, "WS_CONNECT", json.dumps({"session_id": session_id}),
                 _real_ip(websocket)),
            )
        except Exception:
            logger.warning("Failed to write WS_CONNECT audit log for session %s", session_id[:8])

        # Replay strategy on (re)connect.
        #
        # The ring buffer holds raw PTY bytes. For a plain shell (append-only, newline-
        # scrolled output) replaying that byte window just looks like scrollback and is
        # safe. But for a full-screen TUI in the alternate screen buffer (Claude Code,
        # vim, less...) the buffer holds absolute-positioned repaint frames whose
        # enter-alt-screen sequence has usually been evicted by REPLAY_MAX_BYTES. Writing
        # those into the client's freshly reset() grid paints stale text that the next
        # frame only partially overwrites — the "prompt at the top overlaying old
        # history" symptom, seen most often right after exiting Claude.
        #
        # So in alt-screen mode we skip raw replay entirely and instead force the app to
        # emit one full, coherent repaint by nudging its window size (SIGWINCH). The
        # client has already reset() its grid on a replay connect, so the repaint lands
        # on a clean screen. This is size-agnostic and works identically on mobile, where
        # the client also refits and resizes on attach/activation.
        replay_requested = websocket.query_params.get("replay", "") == "1"
        if replay_requested:
            if pty_broadcaster.is_in_alt_screen(session_id):
                pty_service.resize(session_id, session.cols, session.rows)
            else:
                buffer_data = pty_broadcaster.get_raw_buffer(session_id)
                if buffer_data:
                    buffer_data = _neutralize_stale_input_modes(buffer_data)
                    await websocket.send_text(json.dumps({
                        "type": "output",
                        "data": base64.b64encode(buffer_data).decode(),
                    }))
        loop = asyncio.get_event_loop()
        last_pong = loop.time()

        # ── WS writer: output_queue → browser ───────────────────────────────────
        async def _ws_writer():
            while True:
                chunk = await output_queue.get()
                if chunk is pty_broadcaster.SHUTDOWN:
                    # Leave the row RUNNING: startup turns it into RECOVERY_PENDING
                    # and the client's reconnect after the restart recovers it.
                    await websocket.close(code=CLOSE_SERVER_RESTART, reason="Server restarting")
                    break
                if chunk is pty_broadcaster.DETACHED:
                    # Don't touch the session row: a restart may already have
                    # marked it RUNNING on a new process.
                    await websocket.close(code=CLOSE_DETACHED, reason="Session process replaced or ended")
                    break
                if chunk is None:
                    await websocket.send_text(json.dumps({
                        "type": "session_dead",
                        "reason": "Process exited",
                    }))
                    await update_session_status(session_id, SessionStatus.STOPPED)
                    break
                await websocket.send_text(json.dumps({
                    "type": "output",
                    "data": base64.b64encode(chunk).decode(),
                }))
                await mark_active(session_id)

        # ── WS reader: browser → PTY ─────────────────────────────────────────────
        async def _ws_reader():
            nonlocal last_pong
            try:
                async for raw_msg in websocket.iter_text():
                    try:
                        frame = json.loads(raw_msg)
                    except json.JSONDecodeError:
                        continue

                    ftype = frame.get("type")

                    if ftype == "input":
                        data = frame.get("data", "")
                        if not data:
                            continue
                        if not await rate_limiter.allow(session_id, len(data)):
                            # Never drop input silently — the user sees nothing
                            # happen and assumes paste is broken.
                            await websocket.send_text(json.dumps({
                                "type": "error",
                                "message": f"Input of {len(data):,} chars was not sent (too large or too fast)",
                            }))
                            continue
                        encoded = data.encode()
                        # write_session refuses if this fd no longer belongs to the
                        # session (killed/restarted since we attached) — the number
                        # may already be reused by an unrelated file.
                        written = await loop.run_in_executor(
                            None, pty_service.write_session, session_id, master_fd, encoded,
                        )
                        if not written:
                            await websocket.close(code=CLOSE_DETACHED, reason="Session process replaced or ended")
                            return

                    elif ftype == "resize":
                        try:
                            cols = max(20, min(500, int(frame.get("cols", session.cols))))
                            rows = max(5, min(200, int(frame.get("rows", session.rows))))
                        except (ValueError, TypeError):
                            continue
                        pty_service.resize(session_id, cols, rows)

                    elif ftype == "ping":
                        last_pong = loop.time()
                        await websocket.send_text(json.dumps({"type": "pong"}))

            except WebSocketDisconnect:
                pass

        async def _ping_monitor():
            while True:
                await asyncio.sleep(PING_INTERVAL)
                if loop.time() - last_pong > PONG_TIMEOUT:
                    logger.info("Session %s ping timeout", session_id[:8])
                    await websocket.close(code=4000, reason="Ping timeout")
                    break

        writer_task = asyncio.create_task(_ws_writer(), name="ws_writer")
        ws_reader_task = asyncio.create_task(_ws_reader(), name="ws_reader")
        ping_task = asyncio.create_task(_ping_monitor(), name="ping_monitor")

        done, pending = await asyncio.wait(
            [writer_task, ws_reader_task, ping_task],
            return_when=asyncio.FIRST_COMPLETED,
        )
        finished = [t.get_name() for t in done]
        logger.info(
            "Session %s WS task finished: %s (pending: %s)",
            session_id[:8],
            finished,
            [t.get_name() for t in pending],
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    finally:
        pty_broadcaster.unsubscribe(session_id, output_queue)
        if accepted:
            _active_websockets.discard(websocket)
            metrics.ws_connections_active.dec()
            rate_limiter.remove(session_id)
            try:
                await db.execute(
                    "INSERT INTO audit_log (user_id, action, detail, ip_address) VALUES (?, ?, ?, ?)",
                    (user_id, "WS_DISCONNECT", json.dumps({"session_id": session_id}),
                     _real_ip(websocket)),
                )
            except Exception:
                logger.warning("Failed to write WS_DISCONNECT audit log for session %s", session_id[:8])
            logger.info("WS disconnected: session %s", session_id[:8])
