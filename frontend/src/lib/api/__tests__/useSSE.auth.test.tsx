import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useSSE } from '../useSSE'

const refreshSessionOnce = vi.fn<() => Promise<boolean>>()
const expireSession = vi.fn()

vi.mock('../client', () => ({
  getStreamUrl: (id: string) => `/api/v1/reports/${id}/stream`,
}))

vi.mock('../core', () => ({
  authHeaders: () => ({ Authorization: 'Bearer token' }),
  refreshSessionOnce: () => refreshSessionOnce(),
  expireSession: () => expireSession(),
}))

vi.mock('@/lib/telemetry/clientMetrics', () => ({
  recordClientMetric: vi.fn(),
}))

function unauthorized() {
  return Promise.resolve({ ok: false, status: 401, body: null })
}

function openStream() {
  return Promise.resolve({
    ok: true,
    status: 200,
    body: { getReader: () => ({ read: () => new Promise(() => {}) }) },
  })
}

describe('useSSE session handling', () => {
  beforeEach(() => {
    refreshSessionOnce.mockReset()
    expireSession.mockReset()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('renews the session once on 401 and reconnects, like fetch requests do', async () => {
    const fetchMock = vi.fn().mockImplementationOnce(unauthorized).mockImplementation(openStream)
    vi.stubGlobal('fetch', fetchMock)
    refreshSessionOnce.mockResolvedValue(true)

    renderHook(() => useSSE('r1'))

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    expect(refreshSessionOnce).toHaveBeenCalledTimes(1)
    expect(expireSession).not.toHaveBeenCalled()
    expect(fetchMock.mock.calls[1][1].headers).toMatchObject({
      Accept: 'text/event-stream',
      Authorization: 'Bearer token',
    })
  })

  it('expires the session when renewal fails', async () => {
    const fetchMock = vi.fn().mockImplementation(unauthorized)
    vi.stubGlobal('fetch', fetchMock)
    refreshSessionOnce.mockResolvedValue(false)

    renderHook(() => useSSE('r1'))

    await waitFor(() => expect(expireSession).toHaveBeenCalledTimes(1))
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('expires the session when the renewed connection is still unauthorized', async () => {
    const fetchMock = vi.fn().mockImplementation(unauthorized)
    vi.stubGlobal('fetch', fetchMock)
    refreshSessionOnce.mockResolvedValue(true)

    renderHook(() => useSSE('r1'))

    await waitFor(() => expect(expireSession).toHaveBeenCalledTimes(1))
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(refreshSessionOnce).toHaveBeenCalledTimes(1)
  })

  it('tries renewal again after a manual retry', async () => {
    const fetchMock = vi.fn().mockImplementation(unauthorized)
    vi.stubGlobal('fetch', fetchMock)
    refreshSessionOnce.mockResolvedValue(true)

    const { result } = renderHook(() => useSSE('r1'))
    await waitFor(() => expect(expireSession).toHaveBeenCalledTimes(1))

    act(() => result.current.retry())

    await waitFor(() => expect(refreshSessionOnce).toHaveBeenCalledTimes(2))
  })
})
