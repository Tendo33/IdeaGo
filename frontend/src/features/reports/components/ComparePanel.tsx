import { useId, useMemo } from 'react'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { Competitor } from '@/lib/types/research'
import { Button } from '@/components/ui/Button'
import { Dialog } from '@/components/ui/Dialog'
import { ComparePanelDesktopTable } from './ComparePanelDesktopTable'
import { ComparePanelMobileView } from './ComparePanelMobileView'

interface ComparePanelProps {
  competitors: Competitor[]
  onRemove: (competitorId: string) => void
  onClose: () => void
}

export function ComparePanel({ competitors, onRemove, onClose }: ComparePanelProps) {
  const { t } = useTranslation()
  const headingId = useId()

  const allFeatures = useMemo(
    () => Array.from(new Set(competitors.flatMap(competitor => competitor.features))).sort(),
    [competitors],
  )

  if (competitors.length < 2) return null

  return (
    <Dialog
      open={competitors.length >= 2}
      onClose={onClose}
      labelledBy={headingId}
      panelClassName="relative z-10 flex w-full max-w-6xl animate-fade-in"
    >
      <div
        className="flex max-h-[min(88vh,960px)] w-full flex-col border-2 border-border bg-card shadow"
      >
        <div className="flex items-center justify-between px-6 py-5 border-b-2 border-border shrink-0 bg-muted/45">
          <h3 id={headingId} className="text-lg font-semibold font-heading text-foreground">
            {t('report.compare.title', { count: competitors.length })}
          </h3>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            onClick={onClose}
            aria-label={t('report.compare.closePanel')}
          >
            <X className="w-5 h-5" strokeWidth={2} />
          </Button>
        </div>

        <div className="overflow-y-auto overflow-x-hidden flex-1 p-0 sm:p-0">
          <ComparePanelMobileView competitors={competitors} allFeatures={allFeatures} onRemove={onRemove} />
          <ComparePanelDesktopTable competitors={competitors} allFeatures={allFeatures} onRemove={onRemove} />
        </div>
      </div>
    </Dialog>
  )
}

export { CompareFloatingBar } from './CompareFloatingBar'
export type { CompareFloatingBarProps } from './CompareFloatingBar'
export type { ComparePanelProps }
