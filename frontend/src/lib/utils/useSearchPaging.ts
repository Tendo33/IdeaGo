import { useEffect, useState } from 'react'

const SEARCH_DEBOUNCE_MS = 300

/**
 * Search box + page index for a paged, searchable list.
 *
 * `query` is the trimmed search text, settled for 300 ms; the page returns to
 * the first one whenever it changes.
 */
export function useSearchPaging() {
  const [searchInput, setSearchInput] = useState('')
  const [query, setQuery] = useState('')
  const [pageIndex, setPageIndex] = useState(0)
  const [pagedQuery, setPagedQuery] = useState(query)

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(searchInput.trim()), SEARCH_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
  }, [searchInput])

  // Reset during render rather than in an effect (react.dev "adjusting state
  // when a prop changes"), so the list never fetches the old page for a new query.
  if (pagedQuery !== query) {
    setPagedQuery(query)
    setPageIndex(0)
  }

  return { searchInput, setSearchInput, query, pageIndex, setPageIndex }
}
