"""
PTY process manager — spawns and tracks native terminal processes on the host.

Each session is an OS process attached to a PTY master/slave pair.
The master fd is kept open in this process; the browser sees its I/O via WebSocket.
Sessions survive browser disconnects; only explicit delete (or process exit) ends them.
"""
import fcntl
import logging
import os
import signal
import struct
import subprocess
import termios
import threading
from typing import Optional

from app.services import pty_broadcaster

logger = logging.getLogger(__name__)

# In-memory map: session_id → live session info
# This is intentionally not persisted — if the backend restarts, open fds are gone.
_active: dict[str, dict] = {}

# Sessions get an ALLOWLISTED environment, not a copy of the backend's. The
# launcher exports every line of .env into the backend process, so a denylist
# would leak whatever gets added next (SMTP credentials, provider keys, setup
# tokens). Any process in a session — `claude`, a third-party CLI's postinstall,
# a pasted script — runs as this same OS user and can read what we hand it.
#
# Exact names that always pass:
_BASE_ENV_KEYS = frozenset({
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "TZ",
    "LANG", "LANGUAGE", "COLORTERM",
    "SSH_AUTH_SOCK",            # the user's own agent — needed for git over SSH
    "__CF_USER_TEXT_ENCODING",  # macOS locale plumbing
})
# Prefixes that always pass:
_BASE_ENV_PREFIXES = ("LC_", "XDG_")
# Never forwarded, even if named in session.pass_env: the app's own secrets.
_SECRET_ENV_KEYS = frozenset({
    "APP_SECRET",
    "JWT_SECRET",
    "CRYPTO_SALT",
    "SMTP_PASSWORD",
    "NEXUS_SETUP_TOKEN",
})


def _child_env(extra: dict) -> dict:
    """Build the environment for a spawned session from the allowlist plus
    the operator's `session.pass_env` list (config.yml), e.g. ANTHROPIC_API_KEY."""
    from app.config import get_settings
    try:
        pass_env = set(get_settings().session_pass_env or [])
    except Exception:  # settings unavailable (unit tests without env) — base only
        pass_env = set()
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        if k in _SECRET_ENV_KEYS:
            continue
        if k in _BASE_ENV_KEYS or k.startswith(_BASE_ENV_PREFIXES) or k in pass_env:
            env[k] = v
    env.update(extra)
    env["TERM"] = "xterm-256color"
    return env


def _set_winsize(fd: int, rows: int, cols: int) -> None:
    winsize = struct.pack("HHHH", rows, cols, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)


def _close_master(s: dict) -> None:
    """Close a session's master fd once no write to it is in flight.

    Holding the session's write lock means a concurrent write_session() has
    either finished or will see `closed` and back off — so a write can never
    land on the fd number after the kernel hands it to something else (another
    session's PTY, the SQLite file, a socket).
    """
    with s["lock"]:
        if s.get("fd_closed"):
            return
        s["fd_closed"] = True
        try:
            os.close(s["master_fd"])
        except OSError:
            pass


def _kill_with_sigkill(pid: int, proc: subprocess.Popen, s: Optional[dict] = None) -> None:
    """Background thread: sends SIGKILL if process survives 3 s after SIGTERM,
    then closes the master fd (if given) once the process is gone."""
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, OSError):
            pass
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
    # Reap zombie
    try:
        os.waitpid(pid, os.WNOHANG)
    except (ChildProcessError, OSError):
        pass
    # Closed only now: once the child has exited its slave end is gone, so any
    # write still blocked on a full PTY has returned (EIO) and released the lock.
    if s is not None:
        _close_master(s)


def spawn(session_id: str, cmd: list[str], env: dict, cols: int, rows: int) -> int:
    """
    Spawn a PTY process on the host. Returns the child PID.
    Raises on failure.
    """
    master_fd, slave_fd = os.openpty()
    try:
        _set_winsize(slave_fd, rows, cols)

        env_merged = _child_env(env)

        proc = subprocess.Popen(
            cmd,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            close_fds=True,
            env=env_merged,
            start_new_session=True,   # new process group / session
        )
    finally:
        os.close(slave_fd)           # parent doesn't need slave end

    _active[session_id] = {
        "pid": proc.pid,
        "master_fd": master_fd,
        "proc": proc,
        # Set (without the lock) the moment the session is killed; write_session
        # checks it under the lock. The fd itself is closed later, under the lock.
        "closed": False,
        "lock": threading.Lock(),
    }
    pty_broadcaster.register(session_id, master_fd)
    logger.info("Spawned session %s: pid=%d cmd=%s", session_id[:8], proc.pid, cmd)
    return proc.pid


def get_fd(session_id: str) -> Optional[int]:
    """Return the master PTY fd for a session, or None if not active."""
    s = _active.get(session_id)
    return s["master_fd"] if s else None


def write_session(session_id: str, expected_fd: int, data: bytes) -> bool:
    """Write input to a session's PTY only if it is still the process the caller
    attached to. Returns False (and writes nothing) if the session was killed,
    restarted onto another fd, or is shutting down.

    Callers that hold an fd across awaits (the WebSocket reader) must use this
    rather than write_all: after kill() the fd number is released and may be
    reused by an unrelated file. Blocking — run it in an executor.
    """
    s = _active.get(session_id)
    if s is None or s["master_fd"] != expected_fd:
        return False
    with s["lock"]:
        if s["closed"]:
            return False
        write_all(expected_fd, data)
    return True


def write_all(fd: int, data: bytes) -> None:
    """Write every byte to the fd, looping over partial writes (I2).

    os.write may write fewer bytes than requested; a bare os.write can silently
    truncate large keystroke bursts / pasted input. Blocking call — run it in an
    executor from async code.
    """
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        view = view[written:]


def get_pid(session_id: str) -> Optional[int]:
    s = _active.get(session_id)
    return s["pid"] if s else None


def resize(session_id: str, cols: int, rows: int) -> None:
    s = _active.get(session_id)
    if s:
        try:
            _set_winsize(s["master_fd"], rows, cols)
        except OSError:
            pass
        # Explicitly send SIGWINCH so TUI apps (Claude Code) redraw at the new size
        try:
            os.kill(s["pid"], signal.SIGWINCH)
        except (ProcessLookupError, OSError):
            pass


def is_alive(session_id: str) -> bool:
    s = _active.get(session_id)
    if not s:
        return False
    return s["proc"].poll() is None


def kill(session_id: str) -> None:
    """Terminate the process and close the PTY fd. Safe to call multiple times."""
    s = _active.pop(session_id, None)
    if not s:
        return
    s["closed"] = True  # no new writes from here on
    pty_broadcaster.unregister(session_id)
    pid = s["pid"]
    proc = s["proc"]
    try:
        os.kill(pid, signal.SIGTERM)
    except (ProcessLookupError, OSError):
        pass
    # Wait, SIGKILL and close the fd in a background thread so we don't block the
    # event loop (MED-7) or close the fd under a write that is still in flight.
    threading.Thread(target=_kill_with_sigkill, args=(pid, proc, s), daemon=True).start()
    logger.info("Killed session %s (pid=%d)", session_id[:8], pid)


def check_all() -> dict[str, bool]:
    """Return {session_id: is_alive} for all tracked sessions."""
    return {sid: is_alive(sid) for sid in list(_active)}


def kill_all(timeout: float = 5.0) -> None:
    """SIGTERM all PTY processes, wait up to timeout, SIGKILL stragglers."""
    import time as _time
    procs = []
    for session_id in list(_active):
        s = _active.get(session_id)
        if not s:
            continue
        try:
            os.kill(s["pid"], signal.SIGTERM)
            procs.append((session_id, s["pid"], s["proc"]))
        except (ProcessLookupError, OSError):
            pass

    deadline = _time.monotonic() + timeout
    for session_id, pid, proc in procs:
        remaining = max(0, deadline - _time.monotonic())
        try:
            proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, OSError):
                pass

    for session_id in list(_active):
        s = _active.pop(session_id, None)
        if s:
            s["closed"] = True
            pty_broadcaster.unregister(session_id)
            _close_master(s)
    logger.info("kill_all: cleaned up %d sessions", len(procs))
