import { CircleSlash, Sparkles, TriangleAlert, TrendingUp } from 'lucide-react'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { RecommendationType, ResearchReport } from '@/lib/types/research'
import { toPercent } from '@/features/reports/model/format'

function getDecisionTone(
  recommendationType: RecommendationType,
  t: (key: string, options?: Record<string, unknown>) => string,
): {
  badgeLabel: string
  badgeClass: string
  icon: typeof TrendingUp
  title: string
} {
  if (recommendationType === 'no_go') {
    return {
      badgeLabel: t('report.header.decision.badge.noGo'),
      badgeClass: 'border-2 border-danger bg-danger/12 text-danger',
      icon: CircleSlash,
      title: t('report.header.decision.title.noGo'),
    }
  }
  if (recommendationType === 'caution') {
    return {
      badgeLabel: t('report.header.decision.badge.caution'),
      badgeClass: 'border-2 border-warning bg-warning/15 text-foreground',
      icon: TriangleAlert,
      title: t('report.header.decision.title.caution'),
    }
  }
  return {
    badgeLabel: t('report.header.decision.badge.go'),
    badgeClass: 'border-2 border-cta bg-cta/12 text-cta',
    icon: TrendingUp,
    title: t('report.header.decision.title.go'),
  }
}

function buildSummaryBullets(
  report: ResearchReport,
  t: (key: string, options?: Record<string, unknown>) => string,
): string[] {
  const bullets = [
    report.whitespace_opportunities[0]?.wedge
      ? t('report.header.summary.bestEntryWedge', {
          value: report.whitespace_opportunities[0].wedge,
        })
      : '',
    report.pain_signals[0]?.theme
      ? t('report.header.summary.mainPain', {
          value: report.pain_signals[0].theme,
        })
      : '',
    report.commercial_signals[0]?.theme
      ? t('report.header.summary.commercialCue', {
          value: report.commercial_signals[0].theme,
        })
      : '',
    report.differentiation_angles[0]
      ? t('report.header.summary.executionAngle', {
          value: report.differentiation_angles[0],
        })
      : '',
  ]

  return bullets.filter(Boolean).slice(0, 3)
}

interface ReportDecisionHeroProps {
  report: ResearchReport
  keywordText: string
}

export function ReportDecisionHero({
  report,
  keywordText,
}: ReportDecisionHeroProps) {
  const { t } = useTranslation()
  const decisionTone = useMemo(
    () => getDecisionTone(report.recommendation_type, t),
    [report.recommendation_type, t],
  )
  const summaryBullets = useMemo(
    () => buildSummaryBullets(report, t),
    [report, t],
  )
  const opportunityPercent = toPercent(report.opportunity_score?.score) ?? 0
  const DecisionIcon = decisionTone.icon

  return (
    <section className="card">
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.3fr)_minmax(18rem,0.85fr)]">
        <div className="space-y-5 min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <span
              className={`inline-flex items-center gap-2 rounded-none px-3 py-1 text-xs font-bold uppercase tracking-wider ${decisionTone.badgeClass}`}
            >
              <DecisionIcon className="h-3.5 w-3.5" strokeWidth={2.25} />
              {decisionTone.badgeLabel}
            </span>
            <span className="inline-flex items-center gap-2 rounded-none border-2 border-border bg-background px-3 py-1 font-mono text-xs font-bold text-foreground tabular-nums">
              <Sparkles className="h-3.5 w-3.5 text-cta" strokeWidth={2} />
              {t('report.header.opportunityScore', {
                value: opportunityPercent,
              })}
            </span>
          </div>

          <div className="space-y-2.5">
            <h2 className="text-2xl sm:text-3xl font-bold font-heading text-foreground leading-tight">
              {decisionTone.title}
            </h2>
            <p className="text-base leading-relaxed text-foreground break-words">
              {report.go_no_go || report.market_summary}
            </p>
          </div>

          <div className="grid gap-3 sm:grid-cols-3 pt-1">
            <div className="rounded-none border-2 border-border bg-background p-4">
              <p className="text-xs font-semibold text-muted-foreground">
                {t('report.header.metrics.painThemes')}
              </p>
              <p className="mt-1.5 font-mono text-2xl font-bold text-foreground tabular-nums">
                {report.pain_signals.length}
              </p>
            </div>
            <div className="rounded-none border-2 border-border bg-background p-4">
              <p className="text-xs font-semibold text-muted-foreground">
                {t('report.header.metrics.commercialCues')}
              </p>
              <p className="mt-1.5 font-mono text-2xl font-bold text-foreground tabular-nums">
                {report.commercial_signals.length}
              </p>
            </div>
            <div className="rounded-none border-2 border-border bg-background p-4">
              <p className="text-xs font-semibold text-muted-foreground">
                {t('report.header.metrics.whitespaceWedges')}
              </p>
              <p className="mt-1.5 font-mono text-2xl font-bold text-foreground tabular-nums">
                {report.whitespace_opportunities.length}
              </p>
            </div>
          </div>
        </div>

        <div className="flex flex-col justify-between rounded-none border-2 border-border bg-background p-5 min-w-0">
          <div>
            <p className="text-xs font-bold text-muted-foreground">
              {t('report.header.whyThisCall')}
            </p>
            <div className="mt-3.5 space-y-2.5">
              {summaryBullets.length > 0 ? (
                summaryBullets.map(item => (
                  <div
                    key={item}
                    className="rounded-none border border-border bg-muted/45 px-3.5 py-2.5 text-sm leading-snug text-foreground"
                  >
                    {item}
                  </div>
                ))
              ) : (
                <p className="text-sm leading-relaxed text-muted-foreground">
                  {t('report.header.summary.sparse')}
                </p>
              )}
            </div>
          </div>
          <div className="mt-5 border-t-2 border-border pt-3.5 text-sm text-muted-foreground">
            <p className="text-xs font-semibold text-foreground">
              {t('report.header.contextKeywords')}
            </p>
            <p className="mt-1.5 font-mono text-xs leading-relaxed break-words">
              {keywordText}
            </p>
          </div>
        </div>
      </div>
    </section>
  )
}
