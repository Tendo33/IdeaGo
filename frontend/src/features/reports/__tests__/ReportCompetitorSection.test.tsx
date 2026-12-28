import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { ReportCompetitorSection } from '@/features/reports/components/ReportCompetitorSection'
import type { Competitor } from '@/lib/types/research'

const PLATFORM_LABELS: Record<string, string> = {
  'platforms.github': 'GitHub',
  'platforms.xiaohongshu': '小红书',
  'platforms.bilibili': 'B站',
  'platforms.x': 'X',
  'platforms.reddit': 'Reddit',
}

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, options?: Record<string, unknown>) => {
      if (key in PLATFORM_LABELS) {
        return PLATFORM_LABELS[key]
      }
      if (key === 'report.competitors.title') {
        return `Analyzed Competitors (${options?.count}/${options?.total})`
      }
      if (key === 'report.competitors.empty') {
        return 'No competitors match your current filters.'
      }
      if (key === 'report.competitors.clearFilters') {
        return 'Clear platform filters'
      }
      if (key === 'report.competitors.virtualizedHint') {
        return 'Virtualized list enabled'
      }
      if (key === 'report.sort.label') {
        return 'Sort by'
      }
      if (key.startsWith('report.sort.')) {
        return key
      }
      return (options?.defaultValue as string | undefined) ?? key
    },
  }),
}))

vi.mock('framer-motion', () => ({
  motion: {
    div: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  },
  useReducedMotion: () => true,
}))

vi.mock('@/features/reports/components/VirtualizedCompetitorList', () => ({
  VirtualizedCompetitorList: ({ viewMode }: { viewMode: 'grid' | 'list' }) => (
    <div data-testid={`virtualized-${viewMode}`}>{viewMode}</div>
  ),
}))

vi.mock('@/features/reports/components/CompetitorRow', () => ({
  CompetitorRow: ({ competitor }: { competitor: Competitor }) => (
    <div data-testid="competitor-row">{competitor.name}</div>
  ),
}))

vi.mock('@/features/reports/components/CompetitorCard', () => ({
  CompetitorCard: ({ competitor }: { competitor: Competitor }) => (
    <div data-testid="competitor-card">{competitor.name}</div>
  ),
}))

function createCompetitors(count: number): Competitor[] {
  return Array.from({ length: count }, (_, index) => ({
    name: `Competitor ${index + 1}`,
    links: [`https://example-${index + 1}.com`],
    one_liner: 'desc',
    features: [],
    pricing: null,
    strengths: [],
    weaknesses: [],
    relevance_score: 1 - index / Math.max(count, 1),
    source_platforms: ['github'],
    source_urls: [`https://example-${index + 1}.com`],
  }))
}

describe('ReportCompetitorSection', () => {
  it('keeps virtualization enabled for large list views', () => {
    const competitors = createCompetitors(40)
    const competitorRankById = new Map(
      competitors.map((competitor, index) => [competitor.source_urls[0], index + 1]),
    )

    render(
      <ReportCompetitorSection
        allCompetitors={competitors}
        filteredCompetitors={competitors}
        compareSet={new Set()}
        sortBy="relevance"
        setSortBy={vi.fn()}
        platformFilter={new Set()}
        togglePlatform={vi.fn()}
        viewMode="list"
        setViewMode={vi.fn()}
        toggleCompare={vi.fn()}
        competitorRankById={competitorRankById}
      />,
    )

    expect(screen.getByTestId('virtualized-list')).toBeInTheDocument()
    expect(screen.queryByTestId('competitor-row')).not.toBeInTheDocument()
    expect(screen.getByText('Virtualized list enabled')).toBeInTheDocument()
  })

  it('renders localized platform chips only for platforms with hits (plus active filters) and resets empty filters', () => {
    const competitors: Competitor[] = [
      {
        ...createCompetitors(1)[0],
        name: 'Alpha Note',
        source_platforms: ['github', 'xiaohongshu'],
      },
      {
        ...createCompetitors(1)[0],
        name: 'Beta Clip',
        source_urls: ['https://beta.example.com'],
        source_platforms: ['xiaohongshu', 'bilibili'],
      },
    ]
    const togglePlatform = vi.fn()
    const competitorRankById = new Map([
      [competitors[0].source_urls[0], 1],
      [competitors[1].source_urls[0], 2],
    ])

    const { rerender } = render(
      <ReportCompetitorSection
        allCompetitors={competitors}
        filteredCompetitors={competitors}
        compareSet={new Set()}
        sortBy="relevance"
        setSortBy={vi.fn()}
        platformFilter={new Set()}
        togglePlatform={togglePlatform}
        viewMode="grid"
        setViewMode={vi.fn()}
        toggleCompare={vi.fn()}
        competitorRankById={competitorRankById}
      />,
    )

    expect(screen.getByRole('button', { name: /GitHub\s*1/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /小红书\s*2/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /B站\s*1/ })).toBeInTheDocument()
    // Zero-hit platforms are hidden by default so the toolbar stays compact
    expect(screen.queryByRole('button', { name: /Reddit/ })).not.toBeInTheDocument()

    // If an active filter currently has 0 matches, keep its chip visible and offer a clear button
    rerender(
      <ReportCompetitorSection
        allCompetitors={competitors}
        filteredCompetitors={[]}
        compareSet={new Set()}
        sortBy="relevance"
        setSortBy={vi.fn()}
        platformFilter={new Set(['reddit'])}
        togglePlatform={togglePlatform}
        viewMode="grid"
        setViewMode={vi.fn()}
        toggleCompare={vi.fn()}
        competitorRankById={competitorRankById}
      />,
    )

    expect(screen.getByRole('button', { name: /Reddit\s*0/ })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: 'Clear platform filters' }))
    expect(togglePlatform).toHaveBeenCalledWith('reddit')
  })
})
