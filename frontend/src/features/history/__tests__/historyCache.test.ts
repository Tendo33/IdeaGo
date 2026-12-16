import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  clearHistoryCache,
  readHistoryCache,
  writeHistoryCache,
} from '../historyCache'

describe('historyCache', () => {
  beforeEach(() => {
    window.sessionStorage.clear()
  })

  it('returns null when limit changes instead of reusing truncated cached pages', () => {
    writeHistoryCache({
      userId: 'user-1',
      pageIndex: 0,
      limit: 20,
      hasNextPage: true,
      total: 40,
      reports: Array.from({ length: 20 }, (_, index) => ({
        id: `report-${index}`,
        query: `Report ${index}`,
        created_at: '2026-04-01T00:00:00Z',
        competitor_count: 1,
      })),
    })

    expect(readHistoryCache('user-1', 5)).toBeNull()
  })

  it('keeps one first page per page size so Home and History do not evict each other', () => {
    const report = {
      id: 'report-1',
      query: 'Report 1',
      created_at: '2026-04-01T00:00:00Z',
      competitor_count: 1,
    }
    writeHistoryCache({ userId: 'user-1', pageIndex: 0, limit: 5, hasNextPage: false, total: 1, reports: [report] })
    writeHistoryCache({ userId: 'user-1', pageIndex: 0, limit: 20, hasNextPage: false, total: 1, reports: [report] })

    expect(readHistoryCache('user-1', 5)?.reports).toEqual([report])
    expect(readHistoryCache('user-1', 20)?.reports).toEqual([report])
    expect(readHistoryCache('user-2', 5)).toBeNull()
  })

  it('clears persisted history cache', () => {
    writeHistoryCache({
      userId: 'user-1',
      pageIndex: 0,
      limit: 20,
      hasNextPage: false,
      total: 1,
      reports: [{
        id: 'report-1',
        query: 'Report 1',
        created_at: '2026-04-01T00:00:00Z',
        competitor_count: 1,
      }],
    })

    clearHistoryCache()
    expect(readHistoryCache('user-1', 20)).toBeNull()
  })

  it('ignores sessionStorage write failures', () => {
    const setItem = vi
      .spyOn(Storage.prototype, 'setItem')
      .mockImplementation(() => {
        throw new DOMException('Blocked', 'SecurityError')
      })

    expect(() =>
      writeHistoryCache({
        userId: 'user-1',
        pageIndex: 0,
        limit: 20,
        hasNextPage: false,
        total: 0,
        reports: [],
      }),
    ).not.toThrow()

    setItem.mockRestore()
  })

  it('ignores sessionStorage remove failures', () => {
    const removeItem = vi
      .spyOn(Storage.prototype, 'removeItem')
      .mockImplementation(() => {
        throw new DOMException('Blocked', 'SecurityError')
      })

    expect(() => clearHistoryCache()).not.toThrow()

    removeItem.mockRestore()
  })
})
