import type { ReportListItem } from '@/lib/types/research'

const HISTORY_CACHE_STORAGE_KEY = 'ideago-history-cache'

/** First page of a user's report list for one page size (Home uses 5, History 20). */
export interface HistoryCacheSnapshot {
  userId: string
  pageIndex: number
  limit: number
  hasNextPage: boolean
  total: number
  reports: ReportListItem[]
}

interface StoredPage {
  hasNextPage: boolean
  total: number
  reports: ReportListItem[]
}

/** One entry per page size, so pages with different limits never evict each other. */
interface StoredCache {
  userId: string
  pages: Record<string, StoredPage>
}

function readStore(): StoredCache | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.sessionStorage.getItem(HISTORY_CACHE_STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<StoredCache>
    if (typeof parsed.userId !== 'string' || typeof parsed.pages !== 'object' || parsed.pages === null) {
      return null
    }
    return { userId: parsed.userId, pages: parsed.pages }
  } catch {
    return null
  }
}

export function readHistoryCache(userId: string, limit: number): HistoryCacheSnapshot | null {
  const store = readStore()
  if (!store || store.userId !== userId) return null
  const page = store.pages[String(limit)]
  if (
    !page ||
    typeof page.hasNextPage !== 'boolean' ||
    typeof page.total !== 'number' ||
    !Array.isArray(page.reports)
  ) {
    return null
  }
  return { userId, pageIndex: 0, limit, ...page }
}

export function writeHistoryCache(snapshot: HistoryCacheSnapshot): void {
  if (typeof window === 'undefined' || snapshot.pageIndex !== 0) return
  const existing = readStore()
  const pages = existing?.userId === snapshot.userId ? existing.pages : {}
  const next: StoredCache = {
    userId: snapshot.userId,
    pages: {
      ...pages,
      [String(snapshot.limit)]: {
        hasNextPage: snapshot.hasNextPage,
        total: snapshot.total,
        reports: snapshot.reports,
      },
    },
  }
  try {
    window.sessionStorage.setItem(HISTORY_CACHE_STORAGE_KEY, JSON.stringify(next))
  } catch {
    // Ignore storage failures so auth/logout flows do not break in restricted browsers.
  }
}

export function clearHistoryCache(): void {
  if (typeof window === 'undefined') {
    return
  }
  try {
    window.sessionStorage.removeItem(HISTORY_CACHE_STORAGE_KEY)
  } catch {
    // Ignore storage failures so auth/logout flows do not break in restricted browsers.
  }
}
