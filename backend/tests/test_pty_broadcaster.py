"""Tests for the PTY broadcaster (one reader → many subscribers, ring buffer).

The reader loop reads real bytes from an os.pipe, so pub/sub and buffering are
exercised end-to-end without a real terminal.
"""
import asyncio
import os

import pytest

from app.services import pty_broadcaster as bc


def _fresh(sid):
    bc._sessions.pop(sid, None)


class TestRingBuffer:
    def test_get_raw_buffer_empty_for_unknown(self):
        assert bc.get_raw_buffer("nope") == b""

    def test_get_raw_buffer_caps_bytes(self):
        sid = "ring-cap"
        _fresh(sid)
        bc.register(sid, -1)
        state = bc._sessions[sid]
        # Push more than REPLAY_MAX_BYTES worth of data
        chunk = b"x" * 1024
        for _ in range((bc.REPLAY_MAX_BYTES // 1024) + 50):
            state.ring_buffer.append(chunk)
        out = bc.get_raw_buffer(sid)
        assert len(out) <= bc.REPLAY_MAX_BYTES
        _fresh(sid)

    def test_get_buffer_last_n_lines(self):
        sid = "ring-lines"
        _fresh(sid)
        bc.register(sid, -1)
        bc._sessions[sid].ring_buffer.append(b"l1\nl2\nl3\nl4\nl5")
        out = bc.get_buffer(sid, last_n_lines=2)
        assert out == b"l4\nl5"
        _fresh(sid)


class TestSubscription:
    def test_subscribe_unknown_raises(self):
        with pytest.raises(KeyError):
            bc.subscribe("does-not-exist")

    def test_subscribe_cap_enforced(self):
        sid = "sub-cap"
        _fresh(sid)
        bc.register(sid, -1)
        queues = [bc.subscribe(sid) for _ in range(bc.MAX_SUBSCRIBERS_PER_SESSION)]
        assert len(queues) == bc.MAX_SUBSCRIBERS_PER_SESSION
        with pytest.raises(RuntimeError):
            bc.subscribe(sid)
        _fresh(sid)

    def test_unsubscribe_removes_queue(self):
        sid = "sub-remove"
        _fresh(sid)
        bc.register(sid, -1)
        q = bc.subscribe(sid)
        assert q in bc._sessions[sid].subscribers
        bc.unsubscribe(sid, q)
        assert q not in bc._sessions[sid].subscribers
        _fresh(sid)

    def test_broadcast_shutdown_signals_shutdown(self):
        # SHUTDOWN, not None: None means "process exited" and would mark the
        # session STOPPED, excluding it from recovery after the restart.
        sid = "sub-shutdown"
        _fresh(sid)
        bc.register(sid, -1)
        q = bc.subscribe(sid)
        bc.broadcast_shutdown()
        assert q.get_nowait() is bc.SHUTDOWN
        _fresh(sid)


class TestAltScreenTracking:
    def test_unknown_session_not_alt(self):
        assert bc.is_in_alt_screen("nope") is False

    async def test_enter_and_leave_alt_screen(self):
        sid = "alt-basic"
        _fresh(sid)
        r, w = os.pipe()
        try:
            bc.register(sid, r)
            q = bc.subscribe(sid)
            await bc.ensure_reader(sid)

            os.write(w, b"before\x1b[?1049hinside")
            await asyncio.wait_for(q.get(), timeout=2)
            assert bc.is_in_alt_screen(sid) is True

            os.write(w, b"\x1b[?1049lafter")
            await asyncio.wait_for(q.get(), timeout=2)
            assert bc.is_in_alt_screen(sid) is False
        finally:
            bc.unregister(sid)
            for fd in (r, w):
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            _fresh(sid)

    async def test_alt_sequence_split_across_chunks(self):
        sid = "alt-split"
        _fresh(sid)
        r, w = os.pipe()
        try:
            bc.register(sid, r)
            q = bc.subscribe(sid)
            await bc.ensure_reader(sid)

            # First read ends mid-sequence; the completing bytes arrive next read.
            os.write(w, b"\x1b[?104")
            await asyncio.wait_for(q.get(), timeout=2)
            assert bc.is_in_alt_screen(sid) is False  # not yet a full match

            os.write(w, b"9h")
            await asyncio.wait_for(q.get(), timeout=2)
            assert bc.is_in_alt_screen(sid) is True  # carry stitched the sequence
        finally:
            bc.unregister(sid)
            for fd in (r, w):
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            _fresh(sid)

    async def test_last_transition_wins(self):
        sid = "alt-multi"
        _fresh(sid)
        r, w = os.pipe()
        try:
            bc.register(sid, r)
            q = bc.subscribe(sid)
            await bc.ensure_reader(sid)

            # enter, leave, enter in one chunk → ends in alt screen
            os.write(w, b"\x1b[?1049h\x1b[?1049l\x1b[?47h")
            await asyncio.wait_for(q.get(), timeout=2)
            assert bc.is_in_alt_screen(sid) is True
        finally:
            bc.unregister(sid)
            for fd in (r, w):
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            _fresh(sid)


class TestReaderLoop:
    async def test_reader_broadcasts_and_signals_eof(self):
        sid = "reader-pipe"
        _fresh(sid)
        r, w = os.pipe()
        try:
            bc.register(sid, r)
            q = bc.subscribe(sid)
            await bc.ensure_reader(sid)

            os.write(w, b"hello-world")
            # Give the executor-based reader a moment to deliver
            chunk = await asyncio.wait_for(q.get(), timeout=2)
            assert chunk == b"hello-world"

            # Ring buffer should have captured it too
            assert b"hello-world" in bc.get_raw_buffer(sid)

            # Closing the write end → reader sees EOF → subscriber gets None
            os.close(w)
            w = None
            sentinel = await asyncio.wait_for(q.get(), timeout=2)
            assert sentinel is None
        finally:
            bc.unregister(sid)
            for fd in (r, w):
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            _fresh(sid)


class TestUnregisterDetachesSubscribers:
    """A killed/restarted/deleted session must wake every open socket, or the
    socket keeps typing into an fd the backend has already given up."""

    async def test_unregister_wakes_subscribers_with_detached(self):
        sid = "detach-basic"
        _fresh(sid)
        bc.register(sid, -1)
        q1, q2 = bc.subscribe(sid), bc.subscribe(sid)
        bc.unregister(sid)
        assert q1.get_nowait() is bc.DETACHED
        assert q2.get_nowait() is bc.DETACHED
        assert sid not in bc._sessions

    async def test_detached_delivered_even_when_queue_full(self):
        sid = "detach-full"
        _fresh(sid)
        bc.register(sid, -1)
        q = bc.subscribe(sid)
        for _ in range(bc.OUTPUT_QUEUE_MAX):
            q.put_nowait(b"x")
        assert q.full()
        bc.unregister(sid)
        items = [q.get_nowait() for _ in range(q.qsize())]
        assert items[-1] is bc.DETACHED

    async def test_unregister_unknown_is_noop(self):
        bc.unregister("never-registered")


class TestShutdownSentinel:
    async def test_broadcast_shutdown_sends_shutdown_not_eof(self):
        """None would make the socket mark the session STOPPED and lose recovery."""
        sid = "shutdown-sentinel"
        _fresh(sid)
        bc.register(sid, -1)
        q = bc.subscribe(sid)
        for _ in range(bc.OUTPUT_QUEUE_MAX):
            q.put_nowait(b"x")
        bc.broadcast_shutdown()
        items = [q.get_nowait() for _ in range(q.qsize())]
        assert items[-1] is bc.SHUTDOWN
        assert None not in items
        _fresh(sid)
