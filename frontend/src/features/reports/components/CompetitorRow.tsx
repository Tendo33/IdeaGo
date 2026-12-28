import { ExternalLink } from 'lucide-react'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/components/ui/Button'
import { getCompetitorDomId, getCompetitorId } from '@/features/reports/model/competitor'
import { RelevanceRing } from './RelevanceRing'
import { PlatformBadge } from './PlatformBadge'
import type { Competitor } from '@/lib/types/research'
import { safeHttpUrl } from '@/lib/utils/safeUrl'

interface CompetitorRowProps {
  competitor: Competitor
  rank: number
  domId?: string
  compareSelected?: boolean
  onToggleCompare?: (id: string) => void
}

export const CompetitorRow = memo(function CompetitorRow({ competitor, rank, domId, compareSelected, onToggleCompare }: CompetitorRowProps) {
  const { t } = useTranslation()
  // Untrusted, LLM-extracted: only render as a link when it is plain http(s).
  const primaryLink = safeHttpUrl(competitor.links[0])
  const elementId = domId ?? getCompetitorDomId(competitor)

  return (
    <div
      id={elementId}
      className="flex items-center gap-4 px-5 py-4 rounded-none border-2 border-border bg-card transition-all duration-300 group"
    >
      <span className="text-sm font-mono text-muted-foreground w-6 text-right shrink-0">#{rank}</span>
      <RelevanceRing score={competitor.relevance_score} size={44} />

      <div className="min-w-0 flex-1 ml-2">
        <p className="text-base font-medium text-foreground truncate group-hover:text-cta transition-colors" title={competitor.name}>
          {competitor.name}
        </p>
        <p className="text-xs text-muted-foreground truncate" title={competitor.one_liner}>
          {competitor.one_liner}
        </p>
      </div>

      <div className="flex flex-wrap gap-1.5 shrink-0 max-w-40 justify-end">
        {competitor.source_platforms.map(p => <PlatformBadge key={p} platform={p} />)}
      </div>

      <div className="flex items-center gap-2 shrink-0">
        {onToggleCompare && (
          <Button
            type="button"
            variant={compareSelected ? 'chipActive' : 'chip'}
            size="xs"
            onClick={e => { e.stopPropagation(); onToggleCompare(getCompetitorId(competitor)) }}
            className="font-bold uppercase tracking-wider px-2.5"
            aria-label={compareSelected ? t('report.competitors.compareSelected') : t('report.competitors.compareUnselected')}
            aria-pressed={Boolean(compareSelected)}
          >
            {compareSelected ? t('report.competitors.compareSelected') : t('report.competitors.compareUnselected')}
          </Button>
        )}
        {primaryLink && (
          <a
            href={primaryLink}
            target="_blank"
            rel="noopener noreferrer"
            referrerPolicy="no-referrer"
            className="inline-flex min-h-[36px] min-w-[36px] items-center justify-center p-1.5 rounded-none text-muted-foreground hover:text-cta transition-colors focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none"
            aria-label={t('report.accessibility.openCompetitor', { name: competitor.name })}
          >
            <ExternalLink className="w-4 h-4" strokeWidth={2} />
          </a>
        )}
      </div>
    </div>
  )
})
