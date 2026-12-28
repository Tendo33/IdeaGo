import { useState } from 'react'
import { ChevronDown, ReceiptText } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/components/ui/Button'
import type { EvidenceSummary } from '@/lib/types/research'
import { EvidenceSummaryPanel } from './EvidenceSummaryPanel'

export interface EvidenceCostCardProps {
  evidenceSummary: EvidenceSummary | null | undefined
}

export function EvidenceCostCard({ evidenceSummary }: EvidenceCostCardProps) {
  const { t } = useTranslation()
  const [expanded, setExpanded] = useState(false)

  const evidenceItems = Array.isArray(evidenceSummary?.evidence_items)
    ? evidenceSummary.evidence_items
    : []

  return (
    <div className="card space-y-6">
      <div className="flex items-center justify-between gap-4">
        <h3 className="inline-flex items-center gap-2 text-sm font-semibold font-heading text-foreground">
          <ReceiptText className="h-4 w-4 text-cta" strokeWidth={2} />
          {t('report.transparency.evidence.title')}
        </h3>
        {evidenceItems.length > 3 && (
          <Button
            type="button"
            variant="ghost"
            size="inline"
            onClick={() => setExpanded(prev => !prev)}
            className="font-bold uppercase tracking-wider hover:text-cta hover:bg-transparent"
          >
            <ChevronDown
              className={`h-3.5 w-3.5 transition-transform duration-300 ease-out ${expanded ? 'rotate-180' : ''}`}
              strokeWidth={2}
            />
            {expanded ? t('report.hero.showLess') : t('report.hero.readMore')}
          </Button>
        )}
      </div>

      <EvidenceSummaryPanel evidenceSummary={evidenceSummary} expanded={expanded} />
    </div>
  )
}
