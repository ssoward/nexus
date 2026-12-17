import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import type { Terminal } from '@xterm/xterm'

const getWsToken = vi.fn()
vi.mock('@/api/auth', () => ({ getWsToken: (id: string) => getWsToken(id) }))
vi.mock('@/store/toastStore', () => ({ toast: { error: vi.fn(), success: vi.fn(), info: vi.fn() } }))

import { useTerminalSocket } from './useTerminalSocket'

const SID = '12345678-1234-1234-1234-123456789abc'

class FakeWS {
  static OPEN = 1
  static instances: FakeWS[] = []
  readyState = 0
  url: string
  onopen: (() => void) | null = null
  onclose: ((e: { code: number }) => void) | null = null
  onmessage: ((e: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  constructor(url: string) {
    this.url = url
    FakeWS.instances.push(this)
  }
  send() {}
  close() {}
  serverClose(code: number) {
    this.readyState = 3
    this.onclose?.({ code })
  }
}

function fakeTerminal(): Terminal {
  return { writeln: vi.fn(), write: vi.fn(), reset: vi.fn(), cols: 80, rows: 24 } as unknown as Terminal
}

async function flush() {
  // let the awaited getWsToken() promise inside connect() settle
  await act(async () => { await Promise.resolve() })
}

describe('useTerminalSocket reconnect policy', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    FakeWS.instances = []
    getWsToken.mockReset()
    getWsToken.mockResolvedValue('tok')
    vi.stubGlobal('WebSocket', FakeWS)
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('keeps retrying across a backend restart (1012) and reconnects with replay', async () => {
    const onDead = vi.fn()
    renderHook(() => useTerminalSocket({ sessionId: SID, terminal: fakeTerminal(), onDead }))
    await flush()
    expect(FakeWS.instances).toHaveLength(1)

    // Backend shuts down; while it is down the token fetch fails (502).
    getWsToken.mockRejectedValue({ response: { status: 502 } })
    act(() => FakeWS.instances[0].serverClose(1012))
    // More attempts than the ordinary 3-retry budget allows, all failing at the token step
    for (let i = 0; i < 5; i++) {
      await act(async () => { vi.advanceTimersByTime(8_000) })
      await flush()
    }
    expect(getWsToken.mock.calls.length).toBeGreaterThan(4)
    expect(onDead).not.toHaveBeenCalled()

    // Backend is back: the next attempt opens a socket, with replay
    getWsToken.mockResolvedValue('tok2')
    await act(async () => { vi.advanceTimersByTime(8_000) })
    await flush()
    const last = FakeWS.instances[FakeWS.instances.length - 1]
    expect(FakeWS.instances.length).toBeGreaterThan(1)
    expect(last.url).toContain('replay=1')
  })

  it('a token failure (502) schedules a retry instead of giving up', async () => {
    getWsToken.mockRejectedValueOnce({ response: { status: 502 } })
    renderHook(() => useTerminalSocket({ sessionId: SID, terminal: fakeTerminal() }))
    await flush()
    expect(FakeWS.instances).toHaveLength(0)
    await act(async () => { vi.advanceTimersByTime(1_000) })
    await flush()
    expect(FakeWS.instances).toHaveLength(1)
  })

  it('PTY replaced (4409) reconnects with replay', async () => {
    renderHook(() => useTerminalSocket({ sessionId: SID, terminal: fakeTerminal() }))
    await flush()
    act(() => FakeWS.instances[0].serverClose(4409))
    await act(async () => { vi.advanceTimersByTime(1_000) })
    await flush()
    expect(FakeWS.instances).toHaveLength(2)
    expect(FakeWS.instances[1].url).toContain('replay=1')
  })

  it('too many viewers (4429) reports dead and does not retry', async () => {
    const onDead = vi.fn()
    renderHook(() => useTerminalSocket({ sessionId: SID, terminal: fakeTerminal(), onDead }))
    await flush()
    act(() => FakeWS.instances[0].serverClose(4429))
    await act(async () => { vi.advanceTimersByTime(30_000) })
    await flush()
    expect(FakeWS.instances).toHaveLength(1)
    expect(onDead).toHaveBeenCalledWith(expect.stringMatching(/too many viewers/i))
  })

  it('an ordinary drop still uses the short 3-retry budget', async () => {
    renderHook(() => useTerminalSocket({ sessionId: SID, terminal: fakeTerminal() }))
    await flush()
    for (let i = 0; i < 6; i++) {
      act(() => FakeWS.instances[FakeWS.instances.length - 1].serverClose(1006))
      await act(async () => { vi.advanceTimersByTime(8_000) })
      await flush()
    }
    expect(FakeWS.instances).toHaveLength(4) // initial + 3 retries
  })
})
