import { useEffect } from 'react'

const BRAND = 'IdeaGo'

/** Sets `<page> — IdeaGo`, or just `IdeaGo` when no page name is given. */
export function useDocumentTitle(page?: string) {
  const title = page ? `${page} — ${BRAND}` : BRAND
  useEffect(() => {
    document.title = title
  }, [title])
}
