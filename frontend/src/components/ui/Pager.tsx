import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Button } from './Button'

export interface PagerProps {
  pageIndex: number
  pageSize: number
  total?: number
  hasNextPage: boolean
  disabled?: boolean
  onPrevious: () => void
  onNext: () => void
  className?: string
}

export function Pager({
  pageIndex,
  pageSize,
  total,
  hasNextPage,
  disabled = false,
  onPrevious,
  onNext,
  className = '',
}: PagerProps) {
  const { t } = useTranslation()
  const currentPage = pageIndex + 1
  const safePageSize = Math.max(1, pageSize)
  const minTotalPages = hasNextPage ? currentPage + 1 : currentPage
  const totalPages =
    typeof total === 'number' && total > 0
      ? Math.max(minTotalPages, Math.ceil(total / safePageSize))
      : undefined

  return (
    <nav
      aria-label={t('pager.navigation')}
      className={`flex flex-wrap items-center justify-center gap-3 sm:gap-4 ${className}`.trim()}
    >
      <Button
        type="button"
        variant="secondary"
        size="sm"
        onClick={onPrevious}
        disabled={disabled || pageIndex === 0}
        className="gap-1.5"
      >
        <ChevronLeft className="w-4 h-4 shrink-0" strokeWidth={2} aria-hidden="true" />
        <span>{t('pager.previous')}</span>
      </Button>

      <span
        aria-live="polite"
        className="inline-flex min-h-[44px] items-center justify-center border-2 border-border bg-background px-4 py-2 font-mono text-xs sm:text-sm font-bold text-foreground shadow-sm tabular-nums"
      >
        {totalPages !== undefined
          ? t('pager.pageOfTotal', { page: currentPage, total: totalPages })
          : t('pager.pageOnly', { page: currentPage })}
      </span>

      <Button
        type="button"
        variant="secondary"
        size="sm"
        onClick={onNext}
        disabled={disabled || !hasNextPage}
        className="gap-1.5"
      >
        <span>{t('pager.next')}</span>
        <ChevronRight className="w-4 h-4 shrink-0" strokeWidth={2} aria-hidden="true" />
      </Button>
    </nav>
  )
}
