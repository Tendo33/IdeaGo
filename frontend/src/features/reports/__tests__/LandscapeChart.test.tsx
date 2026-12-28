import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { getCompetitorDomId } from '@/features/reports/model/competitor'
import type { Competitor } from '@/lib/types/research'
import { LandscapeChart } from '@/features/reports/components/LandscapeChart'

function makeCompetitor(overrides: Partial<Competitor> = {}): Competitor {
  return {
    name: 'DiffPilot',
    links: ['https://diffpilot.example.com'],
    one_liner: 'Parallel agent worktree diff review desk',
    features: ['worktree-isolation', 'cost-guardrail'],
    pricing: '$19/mo',
    strengths: [],
    weaknesses: [],
    relevance_score: 0.81,
    source_platforms: ['github', 'hackernews'],
    source_urls: ['https://diffpilot.example.com'],
    ...overrides,
  }
}

describe('LandscapeChart', () => {
  it('renders nothing when competitors list is empty', () => {
    const { container } = render(<LandscapeChart competitors={[]} />)
    expect(container.firstChild).toBeNull()
  })

  it('scrolls to stable competitor anchor on SVG dot click and shows tooltip on hover', () => {
    const competitor = makeCompetitor()
    const domId = getCompetitorDomId(competitor)
    const scrollIntoView = vi.fn()

    render(
      <>
        <div id={domId} data-testid="target-card" />
        <LandscapeChart competitors={[competitor]} />
      </>,
    )

    const target = screen.getByTestId('target-card')
    Object.defineProperty(target, 'scrollIntoView', {
      value: scrollIntoView,
      configurable: true,
    })

    const dot = screen.getByTestId('scatter-dot')
    fireEvent.mouseEnter(dot)
    expect(screen.getByTestId('landscape-tooltip')).toHaveTextContent('DiffPilot')
    expect(screen.getByTestId('landscape-tooltip')).toHaveTextContent('81%')

    fireEvent.click(dot)

    expect(scrollIntoView).toHaveBeenCalled()
    expect(target.classList.contains('ring-2')).toBe(true)
  })

  it('offers keyboard focus tooltip preview and activation via accessible competitor jump buttons', () => {
    const competitor = makeCompetitor()
    const domId = getCompetitorDomId(competitor)
    const scrollIntoView = vi.fn()

    render(
      <>
        <div id={domId} data-testid="target-card" />
        <LandscapeChart competitors={[competitor]} />
      </>,
    )

    const target = screen.getByTestId('target-card')
    Object.defineProperty(target, 'scrollIntoView', {
      value: scrollIntoView,
      configurable: true,
    })

    const jumpButton = screen.getByRole('button', {
      name: 'Jump to competitor DiffPilot',
    })
    fireEvent.focus(jumpButton)
    expect(screen.getByTestId('landscape-tooltip')).toHaveTextContent('DiffPilot')

    fireEvent.click(jumpButton)
    expect(scrollIntoView).toHaveBeenCalledTimes(1)
  })

  it('de-stacks co-located competitors with identical feature count and relevance so both dots stay clickable without tooltip occlusion', () => {
    const first = makeCompetitor({
      name: 'WorktreePilot',
      links: ['https://worktreepilot.example.com'],
      source_urls: ['https://worktreepilot.example.com'],
      relevance_score: 0.88,
    })
    const second = makeCompetitor({
      name: 'CollideGuard',
      links: ['https://collideguard.example.com'],
      source_urls: ['https://collideguard.example.com'],
      relevance_score: 0.88,
    })

    render(<LandscapeChart competitors={[first, second]} />)

    const dots = screen.getAllByTestId('scatter-dot')
    expect(dots).toHaveLength(2)

    const c1 = dots[0]!.querySelector('circle')!
    const c2 = dots[1]!.querySelector('circle')!
    const dx = Number(c1.getAttribute('cx')) - Number(c2.getAttribute('cx'))
    const dy = Number(c1.getAttribute('cy')) - Number(c2.getAttribute('cy'))
    expect(Math.hypot(dx, dy)).toBeGreaterThan(10)

    fireEvent.mouseEnter(dots[0]!)
    const tooltip = screen.getByTestId('landscape-tooltip')
    expect(tooltip).toHaveTextContent('WorktreePilot')
    expect(tooltip.className).not.toContain('sm:absolute')
  })
})
