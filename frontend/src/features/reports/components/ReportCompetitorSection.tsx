import { useId, useMemo, type ReactNode } from 'react'
import { motion, useReducedMotion } from 'framer-motion'
import { ArrowUpDown, LayoutGrid, List, RotateCcw, type LucideIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Button } from '@/components/ui/Button'
import { PlatformIcon } from '@/components/platformIcons'
import { CompetitorCard } from '@/features/reports/components/CompetitorCard'
import { CompetitorRow } from '@/features/reports/components/CompetitorRow'
import { VirtualizedCompetitorList } from '@/features/reports/components/VirtualizedCompetitorList'
import { getCompetitorDomIdFromId, getCompetitorId } from '@/features/reports/model/competitor'
import { getPlatformDisplayName } from '@/lib/i18n/platforms'
import type { Platform, ResearchReport } from '@/lib/types/research'
import type { SortKey, ViewMode } from '@/features/reports/hooks/useCompetitorFilters'
import { SORT_OPTIONS } from '@/features/reports/hooks/useCompetitorFilters'
import { SEARCH_PLATFORMS } from '@/lib/types/research'

const cardStagger = {
  hidden: { opacity: 0, y: 16 },
  visible: (index: number) => ({
    opacity: 1,
    y: 0,
    transition: { delay: index * 0.06, duration: 0.4, ease: [0.25, 1, 0.5, 1] as const },
  }),
}

const VIRTUALIZATION_THRESHOLD = 35

interface ReportCompetitorSectionProps {
  allCompetitors: ResearchReport['competitors']
  filteredCompetitors: ResearchReport['competitors']
  compareSet: Set<string>
  sortBy: SortKey
  setSortBy: (sortKey: SortKey) => void
  platformFilter: Set<Platform>
  togglePlatform: (platform: Platform) => void
  viewMode: ViewMode
  setViewMode: (mode: ViewMode) => void
  toggleCompare: (competitorId: string) => void
  competitorRankById: Map<string, number>
}

interface ViewModeToggleButtonProps {
  icon: LucideIcon
  active: boolean
  ariaLabel: string
  onClick: () => void
}

function ViewModeToggleButton({ icon: Icon, active, ariaLabel, onClick }: ViewModeToggleButtonProps) {
  return (
    <Button
      type="button"
      variant={active ? 'chipActive' : 'ghost'}
      size="icon"
      onClick={onClick}
      className="min-w-[40px] min-h-[40px] [@media(pointer:coarse)]:min-w-[44px] [@media(pointer:coarse)]:min-h-[44px] border-0 shadow-none focus-visible:ring-inset"
      aria-label={ariaLabel}
      aria-pressed={active}
    >
      <Icon className="w-4 h-4" strokeWidth={2} />
    </Button>
  )
}

export function ReportCompetitorSection({
  allCompetitors,
  filteredCompetitors,
  compareSet,
  sortBy,
  setSortBy,
  platformFilter,
  togglePlatform,
  viewMode,
  setViewMode,
  toggleCompare,
  competitorRankById,
}: ReportCompetitorSectionProps) {
  const { t } = useTranslation()
  const reduceMotion = useReducedMotion()
  const shouldAnimateCards = !reduceMotion && filteredCompetitors.length <= 20
  const shouldUseVirtualization = filteredCompetitors.length >= VIRTUALIZATION_THRESHOLD
  const sortSelectId = useId()
  const sortLabel = t('report.sort.label', { defaultValue: 'Sort by' })

  const platformCounts = useMemo(() => {
    const counts = new Map<Platform, number>()
    for (const competitor of allCompetitors) {
      const uniquePlatforms = new Set(competitor.source_platforms)
      for (const platform of uniquePlatforms) {
        counts.set(platform, (counts.get(platform) ?? 0) + 1)
      }
    }
    return counts
  }, [allCompetitors])

  const visibleFilterPlatforms = useMemo(
    () =>
      SEARCH_PLATFORMS.filter(
        platform => (platformCounts.get(platform) ?? 0) > 0 || platformFilter.has(platform),
      ),
    [platformCounts, platformFilter],
  )

  const clearAllFilters = () => {
    for (const activePlatform of Array.from(platformFilter)) {
      togglePlatform(activePlatform)
    }
  }

  const renderCardWrapper = (key: string, index: number, margin: string, child: ReactNode) => {
    if (!shouldAnimateCards) {
      return <div key={key}>{child}</div>
    }
    return (
      <motion.div
        key={key}
        data-motion-reveal=""
        custom={index}
        initial="hidden"
        whileInView="visible"
        viewport={{ once: true, margin }}
        variants={cardStagger}
      >
        {child}
      </motion.div>
    )
  }

  return (
    <section id="section-competitors" className="scroll-mt-40 sm:scroll-mt-44">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <h2 className="text-lg font-semibold font-heading text-foreground">
          {t('report.competitors.title', { count: filteredCompetitors.length, total: allCompetitors.length })}
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          <div className="interactive-surface flex items-center [@media(pointer:coarse)]:gap-1.5">
            <ViewModeToggleButton
              icon={LayoutGrid}
              active={viewMode === 'grid'}
              ariaLabel={t('report.competitors.gridView')}
              onClick={() => setViewMode('grid')}
            />
            <ViewModeToggleButton
              icon={List}
              active={viewMode === 'list'}
              ariaLabel={t('report.competitors.listView')}
              onClick={() => setViewMode('list')}
            />
          </div>

          {visibleFilterPlatforms.map(platform => {
            const Icon = PlatformIcon[platform]
            const isSelected = platformFilter.has(platform)
            const count = platformCounts.get(platform) ?? 0
            const label = getPlatformDisplayName(platform, t)
            return (
              <Button
                key={platform}
                type="button"
                variant={isSelected ? 'chipActive' : 'chip'}
                size="chip"
                onClick={() => togglePlatform(platform)}
                aria-pressed={isSelected}
              >
                <Icon className="w-3.5 h-3.5 shrink-0" />
                <span>{label}</span>
                <span
                  className={`inline-flex min-w-[1.25rem] items-center justify-center px-1 py-0.5 text-xs font-mono font-bold leading-none tabular-nums ${
                    isSelected
                      ? 'bg-primary-foreground/20 text-primary-foreground'
                      : 'bg-muted text-foreground'
                  }`}
                >
                  {count}
                </span>
              </Button>
            )
          })}

          <div className="interactive-surface flex min-h-[40px] items-center gap-1.5 rounded-none px-2.5 focus-within:ring-2 focus-within:ring-primary focus-within:ring-offset-2">
            <ArrowUpDown className="w-3.5 h-3.5 text-muted-foreground shrink-0" strokeWidth={2} />
            <label htmlFor={sortSelectId} className="sr-only">
              {sortLabel}
            </label>
            <select
              id={sortSelectId}
              value={sortBy}
              onChange={event => setSortBy(event.target.value as SortKey)}
              className="min-h-[36px] [@media(pointer:coarse)]:min-h-[44px] py-1.5 pr-1 text-xs font-semibold bg-transparent text-foreground border-none outline-none cursor-pointer appearance-none focus:outline-none"
            >
              {SORT_OPTIONS.map(option => (
                <option key={option.value} value={option.value}>
                  {t(`report.sort.${option.value}`)}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {shouldUseVirtualization && (
        <p className="text-xs text-muted-foreground mb-3">{t('report.competitors.virtualizedHint')}</p>
      )}

      {viewMode === 'grid' &&
        (shouldUseVirtualization ? (
          <VirtualizedCompetitorList
            competitors={filteredCompetitors}
            allCompetitors={allCompetitors}
            viewMode="grid"
            compareSet={compareSet}
            onToggleCompare={toggleCompare}
          />
        ) : (() => {
          const firstId = filteredCompetitors.length > 0 ? getCompetitorId(filteredCompetitors[0]) : null
          const firstRank = firstId != null ? (competitorRankById.get(firstId) ?? 1) : 1
          const isFeaturedFirst = firstRank === 1
          const featuredCompetitor = isFeaturedFirst ? filteredCompetitors[0] : null
          const restCompetitors = isFeaturedFirst ? filteredCompetitors.slice(1) : filteredCompetitors

          return (
            <>
              {featuredCompetitor && (() => {
                const competitorId = getCompetitorId(featuredCompetitor)
                return renderCardWrapper(
                  competitorId,
                  0,
                  '-30px',
                  <CompetitorCard
                    competitor={featuredCompetitor}
                    rank={1}
                    domId={getCompetitorDomIdFromId(competitorId)}
                    variant="featured"
                    compareSelected={compareSet.has(competitorId)}
                    onToggleCompare={toggleCompare}
                  />,
                )
              })()}
              <div className="grid gap-4 md:grid-cols-2">
                {restCompetitors.map((competitor, index) => {
                  const competitorId = getCompetitorId(competitor)
                  const domId = getCompetitorDomIdFromId(competitorId)
                  const rank = competitorRankById.get(competitorId) ?? (index + 2)
                  return renderCardWrapper(
                    competitorId,
                    isFeaturedFirst ? index + 1 : index,
                    '-30px',
                    <CompetitorCard
                      competitor={competitor}
                      rank={rank}
                      domId={domId}
                      variant="standard"
                      compareSelected={compareSet.has(competitorId)}
                      onToggleCompare={toggleCompare}
                    />,
                  )
                })}
              </div>
            </>
          )
        })())}

      {viewMode === 'list' &&
        (shouldUseVirtualization ? (
          <VirtualizedCompetitorList
            competitors={filteredCompetitors}
            allCompetitors={allCompetitors}
            viewMode="list"
            compareSet={compareSet}
            onToggleCompare={toggleCompare}
          />
        ) : (
          <div className="space-y-2">
            {filteredCompetitors.map((competitor, index) => {
              const competitorId = getCompetitorId(competitor)
              const domId = getCompetitorDomIdFromId(competitorId)
              const rank = competitorRankById.get(competitorId) ?? (index + 1)
              return renderCardWrapper(
                competitorId,
                index,
                '-20px',
                <CompetitorRow
                  competitor={competitor}
                  rank={rank}
                  domId={domId}
                  compareSelected={compareSet.has(competitorId)}
                  onToggleCompare={toggleCompare}
                />,
              )
            })}
          </div>
        ))}

      {filteredCompetitors.length === 0 && (
        <div className="border-2 border-dashed border-border bg-card p-8 text-center space-y-4">
          <p className="text-sm font-medium text-muted-foreground">{t('report.competitors.empty')}</p>
          {platformFilter.size > 0 && (
            <Button type="button" variant="secondary" size="xs" onClick={clearAllFilters}>
              <RotateCcw className="w-3.5 h-3.5" strokeWidth={2} />
              {t('report.competitors.clearFilters')}
            </Button>
          )}
        </div>
      )}
    </section>
  )
}
