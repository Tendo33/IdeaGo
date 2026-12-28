import type { TFunction } from 'i18next'
import { Activity, ArrowLeft, CheckCircle2, Radar, RotateCcw, XCircle } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/Button'
import { buttonVariants } from '@/components/ui/buttonVariants'
import { HorizontalStepper } from '@/features/reports/components/HorizontalStepper'
import { PlatformIcon } from '@/components/platformIcons'
import { getPlatformDisplayName, isKnownPlatform } from '@/lib/i18n/platforms'
import type { PipelineEvent } from '@/lib/types/research'
import {
  deriveProgressModel,
  type ProgressStepStatus,
} from '@/features/reports/model/progressModel'
import type { LoadPhase } from '@/features/reports/hooks/useReportLifecycle'

function getStatusLabel(t: TFunction, status: ProgressStepStatus): string {
  switch (status) {
    case 'done':
      return t('report.progress.status.done')
    case 'active':
      return t('report.progress.status.active')
    case 'failed':
      return t('report.progress.status.failed')
    case 'cancelled':
      return t('report.progress.status.cancelled')
    default:
      return t('report.progress.status.pending')
  }
}

function ProgressPreview({ events }: { events: PipelineEvent[] }) {
  const { t } = useTranslation()
  const model = deriveProgressModel(events, t)
  const hasIdeaProfileContent = Boolean(
    model.appType || model.targetScenario || model.keywords.length > 0,
  )
  const totalSources = model.sourcePreviews.length

  return (
    <div className="grid lg:grid-cols-[minmax(0,1fr)_340px] xl:grid-cols-[minmax(0,1fr)_380px] gap-8 xl:gap-10 items-start pb-12">
      {/* Main Stamped Stage: Current Focus + 3x3 Live Source Matrix */}
      <div className="flex flex-col gap-8 min-w-0">
        <div className="rounded-none border-2 border-border bg-card p-6 sm:p-7 shadow space-y-6">
          <div className="space-y-3">
            <span className="inline-flex items-center rounded-none border-2 border-border bg-primary px-2.5 py-0.5 text-xs font-bold text-primary-foreground">
              {model.focusLabel}
            </span>
            <h2 className="text-2xl sm:text-3xl lg:text-4xl font-bold font-heading tracking-tight text-foreground leading-tight">
              {model.currentTitle}
            </h2>
            <p className="text-sm sm:text-base text-muted-foreground leading-relaxed max-w-2xl">
              {model.currentDescription}
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
            <div className="rounded-none border-2 border-border bg-background p-4">
              <span className="block text-xs font-semibold text-muted-foreground">
                {t('report.progress.metrics.sourcesDone')}
              </span>
              <div className="mt-1.5 flex items-baseline gap-1.5 font-mono tabular-nums">
                <span className="text-3xl font-bold text-foreground">
                  {model.completedSources}
                </span>
                <span className="text-sm text-muted-foreground">
                  / {totalSources}
                </span>
              </div>
            </div>

            <div className="rounded-none border-2 border-border bg-background p-4">
              <span className="block text-xs font-semibold text-muted-foreground">
                {t('report.progress.metrics.extracted')}
              </span>
              <span className="mt-1.5 block text-3xl font-bold font-mono text-foreground tabular-nums">
                {model.aggregationCount ?? model.extractionCount}
              </span>
            </div>

            <div className="rounded-none border-2 border-border bg-background p-4">
              <span className="block text-xs font-semibold text-muted-foreground">
                {t('report.progress.metrics.activeSources')}
              </span>
              <span className="mt-1.5 block text-3xl font-bold font-mono text-foreground tabular-nums">
                {model.activeSources}
              </span>
            </div>
          </div>
        </div>

        {/* 3x3 Responsive Stamped Source Grid */}
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-bold font-heading text-foreground flex items-center gap-2">
              <Activity className="h-4 w-4 text-primary" strokeWidth={2} />
              {t('report.progress.searchResults')}
            </h3>
            {model.failedSources > 0 && (
              <span className="rounded-none border-2 border-danger bg-danger/10 px-2.5 py-0.5 text-xs font-bold text-danger">
                {t('report.progress.failedSources', {
                  count: model.failedSources,
                })}
              </span>
            )}
          </div>

          <div
            data-testid="progress-source-matrix"
            className="grid grid-cols-1 sm:grid-cols-2 2xl:grid-cols-3 gap-3"
          >
            {model.sourcePreviews.map(source => {
              const Icon = isKnownPlatform(source.platform)
                ? PlatformIcon[source.platform]
                : Activity
              const brandLabel = getPlatformDisplayName(source.platform, t)
              const displayCount =
                source.count ??
                (source.status === 'done' || source.status === 'failed'
                  ? 0
                  : '—')
              const isActive = source.status === 'active'
              const isDone = source.status === 'done'
              const isFailed = source.status === 'failed'

              return (
                <div
                  key={source.platform}
                  className={`flex flex-col justify-between gap-2.5 rounded-none border-2 p-3.5 transition-colors duration-150 min-w-0 ${
                    isActive
                      ? 'border-primary bg-primary/8 shadow-sm'
                      : isFailed
                        ? 'border-danger bg-danger/8'
                        : isDone
                          ? 'border-border bg-card'
                          : 'border-border/60 bg-muted/30'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 min-w-0">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <div
                        className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-none border-2 ${
                          isActive
                            ? 'border-primary bg-primary text-primary-foreground'
                            : isFailed
                              ? 'border-danger bg-danger/15 text-danger'
                              : isDone
                                ? 'border-border bg-background text-foreground'
                                : 'border-border/60 bg-background text-muted-foreground'
                        }`}
                      >
                        <Icon className="h-4 w-4" />
                      </div>
                      <span
                        className="truncate text-sm font-bold text-foreground leading-tight"
                        title={brandLabel}
                      >
                        {brandLabel}
                      </span>
                    </div>

                    <span
                      className={`shrink-0 font-mono text-xl font-bold leading-none tabular-nums ${
                        isActive ? 'text-primary' : 'text-foreground'
                      }`}
                    >
                      {displayCount}
                    </span>
                  </div>

                  <div className="flex items-center justify-between gap-2 pt-0.5">
                    <span
                      className={`whitespace-nowrap text-xs font-semibold ${
                        isActive
                          ? 'text-primary'
                          : isFailed
                            ? 'text-danger'
                            : 'text-muted-foreground'
                      }`}
                    >
                      {getStatusLabel(t, source.status)}
                    </span>
                    <span className="whitespace-nowrap text-xs text-muted-foreground">
                      {t('report.progress.resultUnit')}
                    </span>
                  </div>
                </div>
              )
            })}
          </div>

          {model.extractionCount > 0 && (
            <div className="flex items-center gap-2.5 rounded-none border-2 border-primary bg-primary/10 px-4 py-3 text-sm font-semibold text-foreground">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-primary" strokeWidth={2.25} />
              <span>
                {t('report.progress.potentialCompetitors', {
                  count: model.aggregationCount ?? model.extractionCount,
                })}
              </span>
            </div>
          )}
        </div>
      </div>

      {/* Right Column: Stamped Idea Brief & Live Event Log */}
      <aside className="flex flex-col gap-6 min-w-0">
        {hasIdeaProfileContent && (
          <div className="rounded-none border-2 border-border bg-card p-5 shadow-sm space-y-4">
            <h3 className="text-sm font-bold font-heading text-foreground flex items-center gap-2">
              <Radar className="h-4 w-4 text-primary" strokeWidth={2} />
              {t('report.progress.ideaProfile')}
            </h3>

            <div className="space-y-4">
              {model.appType && (
                <div className="space-y-1">
                  <p className="text-xs font-semibold text-muted-foreground">
                    {t('report.progress.appTypeLabel')}
                  </p>
                  <p className="text-sm font-bold text-foreground">
                    {model.appType}
                  </p>
                </div>
              )}

              {model.keywords.length > 0 && (
                <div className="space-y-1.5">
                  <p className="text-xs font-semibold text-muted-foreground">
                    {t('report.progress.keywordsLabel')}
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {model.keywords.map(keyword => (
                      <span
                        key={keyword}
                        className="inline-flex items-center rounded-none border border-border bg-muted px-2 py-0.5 font-mono text-xs font-medium text-foreground"
                      >
                        {keyword}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {model.targetScenario && (
                <div className="space-y-1">
                  <p className="text-xs font-semibold text-muted-foreground">
                    {t('report.progress.targetScenarioLabel')}
                  </p>
                  <p className="text-sm text-muted-foreground leading-relaxed">
                    {model.targetScenario}
                  </p>
                </div>
              )}
            </div>
          </div>
        )}

        <div className="rounded-none border-2 border-border bg-card p-5 shadow-sm space-y-4">
          <h3 className="text-sm font-bold font-heading text-foreground flex items-center gap-2">
            <span className="h-2.5 w-2.5 rounded-none bg-primary border border-border" />
            {t('report.progress.timeline')}
          </h3>

          {model.feed.length > 0 ? (
            <ol className="space-y-3 border-l-2 border-border pl-4">
              {model.feed.map((item, index) => {
                const isLatest = index === 0
                return (
                  <li
                    key={item.id}
                    className={`relative text-sm leading-snug ${
                      isLatest
                        ? 'font-semibold text-foreground'
                        : 'text-muted-foreground'
                    }`}
                  >
                    <span
                      className={`absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-none border border-border ${
                        isLatest ? 'bg-primary' : 'bg-muted'
                      }`}
                    />
                    {item.label}
                  </li>
                )
              })}
            </ol>
          ) : (
            <p className="text-xs text-muted-foreground">
              {t('report.progress.timelineEmpty')}
            </p>
          )}
        </div>
      </aside>
    </div>
  )
}

interface ReportProgressPaneProps {
  show: boolean
  events: PipelineEvent[]
  isReconnecting: boolean
  loadPhase: LoadPhase
  isComplete: boolean
  isCancelled?: boolean
  isRetrying?: boolean
  reportId: string | undefined
  onCancel: () => void
  onRestart?: () => void
}

export function ReportProgressPane({
  show,
  events,
  isReconnecting,
  loadPhase,
  isComplete,
  isCancelled = false,
  isRetrying = false,
  reportId,
  onCancel,
  onRestart,
}: ReportProgressPaneProps) {
  const { t } = useTranslation()
  if (!show) return null

  return (
    <section className="flex flex-col gap-8 max-w-[1200px] mx-auto w-full px-4 sm:px-6 lg:px-8 pt-6">
      <HorizontalStepper events={events} isReconnecting={isReconnecting} />

      <ProgressPreview events={events} />

      {(loadPhase === 'processing' || !reportId) && !isComplete && !isCancelled && (
        <div className="flex justify-center pb-16">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={onCancel}
            className="gap-2 px-5 hover:border-danger hover:text-danger"
            aria-label={t('report.progress.cancel')}
          >
            <XCircle className="h-4 w-4" strokeWidth={2} />
            {t('report.progress.cancel')}
          </Button>
        </div>
      )}

      {isCancelled && (
        <div className="flex flex-wrap items-center justify-center gap-3 pb-16">
          {onRestart && (
            <Button
              type="button"
              variant="primary"
              size="sm"
              onClick={onRestart}
              disabled={isRetrying}
              className="gap-2 px-5"
            >
              <RotateCcw className="h-4 w-4" strokeWidth={2} />
              {t('report.failed.startAgain')}
            </Button>
          )}
          <Link
            to="/"
            className={buttonVariants({ variant: 'secondary', size: 'sm', className: 'gap-2 px-5' })}
          >
            <ArrowLeft className="h-4 w-4" strokeWidth={2} />
            {t('error.backToHome')}
          </Link>
        </div>
      )}
    </section>
  )
}
