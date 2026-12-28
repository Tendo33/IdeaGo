import { useEffect, useRef, useState, memo, useId } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft, Trash2, Clock, Users, FileText, Search, Loader2 } from 'lucide-react'
import { deleteReport } from '@/lib/api/client'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'
import { Alert } from '@/components/ui/Alert'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import { buttonVariants } from '@/components/ui/buttonVariants'
import { Dialog } from '@/components/ui/Dialog'
import { Pager } from '@/components/ui/Pager'
import type { ReportListItem } from '@/lib/types/research'
import { formatAppDate } from '@/lib/utils/dateLocale'
import { useAuth } from '@/lib/auth/useAuth'
import { useReportsList } from '@/features/history/useReportsList'
import { clearHistoryCache } from '@/features/history/historyCache'

import { useDocumentTitle } from '@/lib/utils/useDocumentTitle'
import { useSearchPaging } from '@/lib/utils/useSearchPaging'

const PAGE_SIZE = 20

interface HistoryReportCardProps {
  report: ReportListItem;
  isDeleting: boolean;
  onDelete: (id: string, e: React.MouseEvent) => void;
  t: (key: string) => string;
  language: string;
}

const HistoryReportCard = memo(function HistoryReportCard({ report, isDeleting, onDelete, t, language }: HistoryReportCardProps) {
  return (
    <div className="group relative flex items-center justify-between gap-4 border-2 border-border bg-card p-4 sm:p-5 shadow hover:translate-x-[2px] hover:translate-y-[2px] hover:shadow-sm transition-all duration-150 focus-within:ring-2 focus-within:ring-primary focus-within:ring-offset-2">
      <Link
        to={`/reports/${report.id}`}
        className="min-w-0 flex-1 py-1 outline-none"
        title={report.query}
        aria-label={report.query}
      >
        <span className="truncate block text-base sm:text-xl font-black text-foreground transition-colors duration-150 group-hover:text-primary">
          {report.query}
        </span>
        <span className="mt-2.5 flex flex-wrap items-center gap-2 sm:gap-3">
          <Badge variant="secondary">
            <Clock className="h-3.5 w-3.5" />
            {formatAppDate(report.created_at, language)}
          </Badge>
          <Badge variant="accent">
            <Users className="h-3.5 w-3.5" />
            {report.competitor_count} {t('home.competitors')}
          </Badge>
        </span>
      </Link>
      <Button
        type="button"
        variant="secondary"
        size="icon"
        onClick={e => onDelete(report.id, e)}
        disabled={isDeleting}
        className="shrink-0 p-3 text-muted-foreground hover:bg-destructive hover:text-destructive-foreground hover:border-destructive"
        aria-label={isDeleting ? t('history.deleting') : t('history.delete')}
      >
        {isDeleting ? (
          <Loader2 className="h-5 w-5 animate-spin" />
        ) : (
          <Trash2 className="h-5 w-5" />
        )}
      </Button>
    </div>
  )
})

export function HistoryPage() {
  const { t, i18n } = useTranslation()
  const { user } = useAuth()
  const language = i18n.resolvedLanguage ?? i18n.language
  const currentUserId = user?.id ?? ''
  useDocumentTitle(t('history.title'))
  const {
    searchInput: searchQuery,
    setSearchInput: setSearchQuery,
    query: debouncedQuery,
    pageIndex,
    setPageIndex,
  } = useSearchPaging()
  const [deletingIds, setDeletingIds] = useState<Set<string>>(new Set())
  const [reportToDelete, setReportToDelete] = useState<string | null>(null)
  const titleId = useId()
  const descriptionId = useId()
  const hasLoadedOnce = useRef(false)
  const hasActiveSearch = searchQuery.trim().length > 0 || debouncedQuery.length > 0
  const {
    reports,
    total,
    hasNextPage,
    loading,
    error,
    refresh,
  } = useReportsList({
    userId: currentUserId,
    limit: PAGE_SIZE,
    pageIndex,
    query: debouncedQuery,
  })
  useEffect(() => {
    if (!loading) hasLoadedOnce.current = true
  }, [loading])

  // Only the very first load blanks the page. Later refreshes (paging, search,
  // delete) dim the existing list instead of collapsing the layout.
  const isFirstLoad = loading && !hasLoadedOnce.current
  const showSearchInput = !isFirstLoad || hasActiveSearch

  useEffect(() => {
    if (loading || error || reports.length > 0 || pageIndex === 0 || hasNextPage) {
      return
    }
    setPageIndex(previous => Math.max(0, previous - 1))
  }, [error, hasNextPage, loading, pageIndex, reports.length, setPageIndex])

  const handleDeleteClick = (id: string, e: React.MouseEvent) => {
    e.stopPropagation()
    if (deletingIds.has(id)) return
    setReportToDelete(id)
  }

  const confirmDelete = async () => {
    if (!reportToDelete) return
    const id = reportToDelete
    setReportToDelete(null)

    setDeletingIds(previous => {
      const next = new Set(previous)
      next.add(id)
      return next
    })

    try {
      await deleteReport(id)
      clearHistoryCache()
      toast.success(t('history.deleted', 'Report deleted'))
      if (reports.length === 1 && pageIndex > 0) {
        setPageIndex(previous => Math.max(0, previous - 1))
      } else {
        await refresh({ invalidateCache: true })
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : t('history.errorDelete')
      toast.error(msg)
    } finally {
      setDeletingIds(previous => {
        const next = new Set(previous)
        next.delete(id)
        return next
      })
    }
  }

  return (
    <>
      <div className="app-shell max-w-5xl pt-8 pb-16">
        <Link
          to="/"
          className={buttonVariants({ variant: 'secondary', size: 'sm', className: "mb-8" })}
        >
          <ArrowLeft className="w-4 h-4 mr-2" />
          {t('history.back')}
        </Link>

        <div className="border-4 border-border bg-card p-6 md:p-8 mb-8 shadow-lg">
          <div className="flex flex-col gap-5 md:flex-row md:items-end md:justify-between">
            <div>
              <h1 className="text-3xl md:text-4xl font-black tracking-tight mb-1.5">
                {t('history.title')}
              </h1>
              <p className="text-sm font-medium text-muted-foreground font-mono tabular-nums">
                {isFirstLoad
                  ? t('loading.page')
                  : t('history.summaryCount', { count: total })}
              </p>
            </div>
            {showSearchInput && (
              <div className="relative w-full md:w-80">
                <Search className="pointer-events-none absolute left-4 top-1/2 h-5 w-5 -translate-y-1/2 text-muted-foreground" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={e => setSearchQuery(e.target.value)}
                  placeholder={t('history.filterPlaceholder')}
                  aria-label={t('history.filterPlaceholder')}
                  className="w-full border-2 border-border bg-background pl-12 pr-4 py-3 text-sm font-bold placeholder:text-muted-foreground focus:outline-none focus:ring-0 focus:border-primary focus:shadow shadow-primary transition-all"
                />
              </div>
            )}
          </div>
        </div>

        {error && (
          <Alert variant="destructive" className="mb-8" role="alert">
            <span className="font-bold">{error}</span>
          </Alert>
        )}

        {isFirstLoad && (
          <div className="space-y-4" aria-busy="true">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="h-24 w-full bg-muted border-2 border-border animate-pulse"></div>
            ))}
          </div>
        )}

        {!isFirstLoad && !loading && !error && reports.length === 0 && !hasActiveSearch && (
          <div className="border-4 border-dashed border-border bg-card p-16 text-center shadow-none">
            <FileText className="mx-auto mb-4 h-12 w-12 text-muted-foreground/50" />
            <p className="mb-6 text-lg font-bold uppercase tracking-widest text-muted-foreground">{t('history.emptyState')}</p>
            <Link
              to="/"
              className={buttonVariants({ variant: 'primary', size: 'md' })}
            >
              {t('history.startFirst')}
            </Link>
          </div>
        )}

        {reports.length > 0 && (
          <div
            className={`space-y-4 transition-opacity ${loading ? 'opacity-60 pointer-events-none' : ''}`}
            aria-busy={loading}
          >
            {reports.map(report => (
              <HistoryReportCard
                key={report.id}
                report={report}
                isDeleting={deletingIds.has(report.id)}
                onDelete={handleDeleteClick}
                t={t}
                language={language}
              />
            ))}
          </div>
        )}

        {!isFirstLoad && !loading && reports.length === 0 && hasActiveSearch && (
          <div className="py-12 text-center border-2 border-dashed border-border bg-muted/20">
            <p className="text-base font-bold uppercase tracking-widest text-muted-foreground">
              {t('history.noMatch', { query: searchQuery })}
            </p>
          </div>
        )}

        {!isFirstLoad && !error && (reports.length > 0 || pageIndex > 0) && (
          <Pager
            className="mt-10"
            pageIndex={pageIndex}
            pageSize={PAGE_SIZE}
            total={total}
            hasNextPage={hasNextPage}
            disabled={loading}
            onPrevious={() => setPageIndex(previous => Math.max(0, previous - 1))}
            onNext={() => setPageIndex(previous => previous + 1)}
          />
        )}
      </div>

      <Dialog
        open={reportToDelete !== null}
        onClose={() => setReportToDelete(null)}
        labelledBy={titleId}
        describedBy={descriptionId}
        panelClassName="w-full max-w-sm border-4 border-border bg-card p-6 shadow-lg"
      >
        <div
          className="w-full"
          onClick={e => e.stopPropagation()}
        >
          <h3 id={titleId} className="text-xl font-black uppercase tracking-tight mb-2 text-foreground">
            {t('history.deleteConfirmTitle')}
          </h3>
          <p id={descriptionId} className="text-sm font-medium text-muted-foreground mb-6">
            {t('history.deleteConfirm')}
          </p>
          <div className="flex gap-3 justify-end">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setReportToDelete(null)}
            >
              {t('common.cancel')}
            </Button>
            <Button
              variant="destructive"
              size="sm"
              onClick={confirmDelete}
            >
              {t('common.delete')}
            </Button>
          </div>
        </div>
      </Dialog>
    </>
  )
}
