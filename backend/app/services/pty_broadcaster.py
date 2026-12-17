"""
One PTY reader task per session; fans output to any number of WebSocket subscribers.

Without this, two browser tabs both calling os.read(master_fd) race for chunks —
each tab gets roughly half the output and appears broken.

Lifecycle
---------
register()       called by pty_service.spawn() — stores the fd, no task yet
ensure_reader()  called from async context after spawn (session_service) — starts the task
subscribe()      called per WebSocket connection — returns a dedicated output queue
unsubscribe()    called on WebSocket disconnect — removes the queue
unregister()     called by pty_service.kill() — cancels the task, wakes every
                 subscriber with DETACHED and cleans up

Queue items: bytes (output), None (the process exited on its own), DETACHED
(the session was killed / restarted / deleted by the backend — the socket must
let go of it without recording the session as stopped, because a restart may
already have put a new process under the same session id), or SHUTDOWN (the
backend is stopping; the session stays RUNNING in the DB so startup can mark it
RECOVERY_PENDING and the client's reconnect recovers it).
"""
import asyncio
import errno
import logging
import os
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

OUTPUT_QUEUE_MAX = 500
MAX_SUBSCRIBERS_PER_SESSION = 5  # MED-8: cap concurrent viewers per session
RING_BUFFER_MAX = 1000  # chunks retained for replay / orchestration

# Alternate-screen-buffer enter/leave sequences (DEC private modes 47, 1047, 1049).
# TUI apps like Claude Code, vim, and less use these; the "h" variants enter the
# alt buffer, the "l" variants leave it. We track the running state so replay can
# avoid dumping raw, absolute-positioned repaint frames (whose enter sequence has
# usually been evicted by the byte cap) that would overlay stale text. See ws.py.
_ALT_SCREEN_RE = re.compile(rb"\x1b\[\?(?:1049|1047|47)(h|l)")
# Longest sequence is 8 bytes (\x1b[?1049h); keep a 7-byte tail so a sequence
# split across two os.read() chunks is still matched on the next scan.
_ALT_CARRY_BYTES = 7


@dataclass
class _State:
    master_fd: int
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    task: Optional[asyncio.Task] = None
    closed: bool = False
    ring_buffer: deque = field(default_factory=lambda: deque(maxlen=RING_BUFFER_MAX))
    last_output_time: float = 0.0  # monotonic time of last output
    in_alt_screen: bool = False  # True while the app holds the alternate screen buffer
    alt_carry: bytes = b""  # trailing bytes retained to match split alt-screen sequences


_sessions: dict[str, _State] = {}

# Sentinels put on subscriber queues. Distinct from None (EOF).
DETACHED = object()   # by unregister(): session killed/restarted/deleted
SHUTDOWN = object()   # by broadcast_shutdown(): backend stopping


def _put_final(q: asyncio.Queue, item) -> None:
    """Deliver a terminal sentinel even if the queue is full of unread output.

    Dropping the sentinel would leave the socket's writer waiting forever on a
    session that no longer exists, so evict the oldest chunk to make room.
    """
    try:
        q.put_nowait(item)
    except asyncio.QueueFull:
        try:
            q.get_nowait()
        except asyncio.QueueEmpty:
            pass
        q.put_nowait(item)


# ── Lifecycle ────────────────────────────────────────────────────────────────

def register(session_id: str, master_fd: int) -> None:
    """Sync — safe to call from pty_service.spawn()."""
    _sessions[session_id] = _State(master_fd=master_fd)


def unregister(session_id: str) -> None:
    """Sync — safe to call from pty_service.kill()."""
    state = _sessions.pop(session_id, None)
    if state is None:
        return
    state.closed = True
    for q in list(state.subscribers):
        _put_final(q, DETACHED)
    state.subscribers.clear()
    if state.task and not state.task.done():
        state.task.cancel()


async def ensure_reader(session_id: str) -> None:
    """Start the broadcast reader task if not already running.
    Must be called from an async context after spawn."""
    state = _sessions.get(session_id)
    if state and not state.closed and (state.task is None or state.task.done()):
        state.task = asyncio.create_task(_reader_loop(session_id))


# ── Pub/sub ──────────────────────────────────────────────────────────────────

def subscribe(session_id: str) -> asyncio.Queue:
    """Return a per-connection output queue. Caller must unsubscribe on disconnect."""
    state = _sessions.get(session_id)
    if state is None:
        raise KeyError(f"No broadcaster registered for session {session_id!r}")
    if not state.closed and len(state.subscribers) >= MAX_SUBSCRIBERS_PER_SESSION:
        raise RuntimeError(
            f"Maximum concurrent viewers ({MAX_SUBSCRIBERS_PER_SESSION}) reached for session {session_id!r}"
        )
    q: asyncio.Queue = asyncio.Queue(maxsize=OUTPUT_QUEUE_MAX)
    if state.closed:
        # PTY already dead — immediately signal the subscriber
        q.put_nowait(None)
    else:
        state.subscribers.add(q)
    return q


def unsubscribe(session_id: str, q: asyncio.Queue) -> None:
    state = _sessions.get(session_id)
    if state:
        state.subscribers.discard(q)


def broadcast_shutdown() -> None:
    """Signal all subscribers that the backend is shutting down.

    Uses SHUTDOWN, not None: None makes the socket record "Process exited" and
    mark the session STOPPED, which would exclude it from recovery on restart.
    """
    for session_id, state in _sessions.items():
        state.closed = True
        for q in list(state.subscribers):
            _put_final(q, SHUTDOWN)
        state.subscribers.clear()


REPLAY_MAX_BYTES = 512 * 1024  # Cap replay at 512 KB to limit memory/bandwidth spikes


def get_raw_buffer(session_id: str) -> bytes:
    """Return recent ring buffer contents as raw bytes for replay, capped to REPLAY_MAX_BYTES."""
    state = _sessions.get(session_id)
    if state is None:
        return b""
    # Walk backwards from the newest chunks to stay within the byte cap
    chunks: list[bytes] = []
    total = 0
    for chunk in reversed(state.ring_buffer):
        if total + len(chunk) > REPLAY_MAX_BYTES:
            break
        chunks.append(chunk)
        total += len(chunk)
    chunks.reverse()
    return b"".join(chunks)


def get_buffer(session_id: str, last_n_lines: int = 100) -> bytes:
    """Return the last N lines of terminal output from the ring buffer."""
    state = _sessions.get(session_id)
    if state is None:
        return b""
    raw = b"".join(state.ring_buffer)
    lines = raw.split(b"\n")
    return b"\n".join(lines[-last_n_lines:])


def get_last_output_time(session_id: str) -> float:
    """Return monotonic time of the last output chunk, or 0 if unknown."""
    state = _sessions.get(session_id)
    return state.last_output_time if state else 0.0


def is_in_alt_screen(session_id: str) -> bool:
    """True if the session's app currently holds the alternate screen buffer."""
    state = _sessions.get(session_id)
    return bool(state and state.in_alt_screen)


# ── Internal reader ──────────────────────────────────────────────────────────

async def _reader_loop(session_id: str) -> None:
    state = _sessions.get(session_id)
    if state is None:
        return

    master_fd = state.master_fd
    loop = asyncio.get_event_loop()

    def _read() -> bytes:
        try:
            return os.read(master_fd, 4096)
        except OSError as e:
            if e.errno in (errno.EIO, errno.EBADF, errno.EPIPE):
                return b""
            logger.warning("PTY read error session=%s: %s", session_id[:8], e)
            return b""

    logger.debug("PTY broadcaster started  session=%s", session_id[:8])

    while True:
        chunk = await loop.run_in_executor(None, _read)

        current = _sessions.get(session_id)
        if current is not state:
            # Unregistered, or restarted onto a new PTY under the same id —
            # this reader's fd is no longer the session's.
            break

        if not chunk:
            # PTY closed — notify all subscribers and stop
            state.closed = True
            for q in list(state.subscribers):
                _put_final(q, None)
            state.subscribers.clear()
            break

        from app.services.metrics import pty_bytes_read_total
        pty_bytes_read_total.inc(len(chunk))
        state.ring_buffer.append(chunk)
        state.last_output_time = time.monotonic()

        # Track alternate-screen enter/leave so replay can render coherently.
        # Scan carry+chunk so a sequence straddling two reads is still caught;
        # the last match in the window wins (that's the current buffer state).
        scan = state.alt_carry + chunk
        last = None
        for last in _ALT_SCREEN_RE.finditer(scan):
            pass
        if last is not None:
            state.in_alt_screen = last.group(1) == b"h"
        state.alt_carry = scan[-_ALT_CARRY_BYTES:]

        # Broadcast to every connected tab
        for q in list(state.subscribers):
            try:
                q.put_nowait(chunk)
            except asyncio.QueueFull:
                # Drop oldest chunk to make room for the newest
                try:
                    q.get_nowait()
                    q.put_nowait(chunk)
                except Exception:
                    pass

    logger.debug("PTY broadcaster stopped  session=%s", session_id[:8])
