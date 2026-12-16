import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useSearchPaging } from './useSearchPaging'

describe('useSearchPaging', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('settles the trimmed query after 300 ms and returns to the first page', () => {
    const { result } = renderHook(() => useSearchPaging())
    act(() => result.current.setPageIndex(2))

    act(() => result.current.setSearchInput('  idea '))
    act(() => vi.advanceTimersByTime(299))
    expect(result.current.query).toBe('')
    expect(result.current.pageIndex).toBe(2)

    act(() => vi.advanceTimersByTime(1))
    expect(result.current.query).toBe('idea')
    expect(result.current.pageIndex).toBe(0)
  })

  it('keeps the page when the settled query does not change', () => {
    const { result } = renderHook(() => useSearchPaging())
    act(() => vi.advanceTimersByTime(300))
    act(() => result.current.setPageIndex(1))
    act(() => result.current.setSearchInput(' '))
    act(() => vi.advanceTimersByTime(300))
    expect(result.current.pageIndex).toBe(1)
  })
})
