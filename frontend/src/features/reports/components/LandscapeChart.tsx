import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { useReducedMotion } from 'framer-motion'
import { useTranslation } from 'react-i18next'
import { getCompetitorDomId } from '@/features/reports/model/competitor'
import type { Competitor } from '@/lib/types/research'
import { Button } from '@/components/ui/Button'

interface LandscapeChartProps {
  competitors: Competitor[]
}

interface DataPoint {
  name: string
  oneLiner: string
  features: number
  relevance: number
  sources: number
  domId: string
}

interface PositionedPoint extends DataPoint {
  cx: number
  cy: number
  rawCx: number
  rawCy: number
}

const ZONE_COLORS = {
  high: 'var(--primary)',
  medium: 'var(--warning)',
  low: 'var(--color-text-dim)',
} as const

const SVG_WIDTH = 640
const SVG_HEIGHT = 264
const PLOT_MARGIN = { top: 18, right: 26, bottom: 44, left: 54 } as const
const PLOT_WIDTH = SVG_WIDTH - PLOT_MARGIN.left - PLOT_MARGIN.right
const PLOT_HEIGHT = SVG_HEIGHT - PLOT_MARGIN.top - PLOT_MARGIN.bottom
const Y_TICKS = [0, 20, 40, 60, 80, 100] as const
const COLLISION_DISTANCE_PX = 14
const SPREAD_RADIUS_PX = 10

function getColor(relevance: number): string {
  if (relevance >= 70) return ZONE_COLORS.high
  if (relevance >= 40) return ZONE_COLORS.medium
  return ZONE_COLORS.low
}

function getRadius(sources: number): number {
  if (sources >= 3) return 9
  if (sources >= 2) return 7.5
  return 6
}

function buildXTicks(domainMax: number): number[] {
  const step = Math.max(1, Math.ceil(domainMax / 6))
  const ticks: number[] = []
  for (let v = 0; v <= domainMax; v += step) {
    ticks.push(v)
  }
  if (ticks[ticks.length - 1] !== domainMax) {
    ticks.push(domainMax)
  }
  return ticks
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

function spreadOverlappingPoints(
  points: DataPoint[],
  toX: (features: number) => number,
  toY: (relevance: number) => number,
): PositionedPoint[] {
  const rawPoints = points.map((point, idx) => ({
    ...point,
    idx,
    rawCx: toX(point.features),
    rawCy: toY(point.relevance),
  }))

  const clusters: Array<{ centerX: number; centerY: number; members: typeof rawPoints }> = []
  for (const pt of rawPoints) {
    const existing = clusters.find(
      cluster =>
        Math.hypot(cluster.centerX - pt.rawCx, cluster.centerY - pt.rawCy) <
        COLLISION_DISTANCE_PX,
    )
    if (existing) {
      existing.members.push(pt)
    } else {
      clusters.push({ centerX: pt.rawCx, centerY: pt.rawCy, members: [pt] })
    }
  }

  const byIndex = new Map<number, PositionedPoint>()
  const minX = PLOT_MARGIN.left + 8
  const maxX = PLOT_MARGIN.left + PLOT_WIDTH - 8
  const minY = PLOT_MARGIN.top + 8
  const maxY = PLOT_MARGIN.top + PLOT_HEIGHT - 8

  for (const cluster of clusters) {
    const count = cluster.members.length
    if (count === 1) {
      const only = cluster.members[0]!
      byIndex.set(only.idx, { ...only, cx: only.rawCx, cy: only.rawCy })
      continue
    }
    const ringRadius = SPREAD_RADIUS_PX + Math.min(6, (count - 2) * 2)
    cluster.members.forEach((member, clusterIdx) => {
      const angle = -Math.PI / 2 + (2 * Math.PI * clusterIdx) / count
      const cx = clamp(
        cluster.centerX + Math.cos(angle) * ringRadius,
        minX,
        maxX,
      )
      const cy = clamp(
        cluster.centerY + Math.sin(angle) * ringRadius,
        minY,
        maxY,
      )
      byIndex.set(member.idx, { ...member, cx, cy })
    })
  }

  return rawPoints.map(pt => byIndex.get(pt.idx)!)
}

export function LandscapeChart({ competitors }: LandscapeChartProps) {
  const { t } = useTranslation()
  const chartTitleId = useId()
  const highlightTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const prefersReducedMotion = useReducedMotion()
  const highlightedElementRef = useRef<HTMLElement | null>(null)
  const [activeDomId, setActiveDomId] = useState<string | null>(null)

  useEffect(
    () => () => {
      if (highlightTimerRef.current) {
        clearTimeout(highlightTimerRef.current)
        highlightTimerRef.current = null
      }
      if (highlightedElementRef.current) {
        highlightedElementRef.current.classList.remove('ring-2', 'ring-primary')
        highlightedElementRef.current = null
      }
    },
    [],
  )

  const data: DataPoint[] = useMemo(
    () =>
      competitors.map(c => ({
        name: c.name,
        oneLiner: c.one_liner,
        features: c.features.length,
        relevance: Math.min(100, Math.max(0, Math.round(c.relevance_score * 100))),
        sources: c.source_platforms.length,
        domId: getCompetitorDomId(c),
      })),
    [competitors],
  )

  const domainMaxX = useMemo(
    () => (data.length > 0 ? Math.max(...data.map(d => d.features), 1) + 1 : 2),
    [data],
  )

  const positionedPoints = useMemo(() => {
    const toX = (features: number) =>
      PLOT_MARGIN.left + (features / domainMaxX) * PLOT_WIDTH
    const toY = (relevance: number) =>
      PLOT_MARGIN.top + PLOT_HEIGHT - (relevance / 100) * PLOT_HEIGHT
    return spreadOverlappingPoints(data, toX, toY)
  }, [data, domainMaxX])

  if (positionedPoints.length === 0) return null

  const xTicks = buildXTicks(domainMaxX)
  const toX = (features: number) =>
    PLOT_MARGIN.left + (features / domainMaxX) * PLOT_WIDTH
  const toY = (relevance: number) =>
    PLOT_MARGIN.top + PLOT_HEIGHT - (relevance / 100) * PLOT_HEIGHT

  const activePoint =
    positionedPoints.find(d => d.domId === activeDomId) ?? null
  const orderedSvgPoints = activePoint
    ? [
        ...positionedPoints.filter(d => d.domId !== activePoint.domId),
        activePoint,
      ]
    : positionedPoints

  const handleClick = (d: DataPoint) => {
    const el = document.getElementById(d.domId)
    if (!el) return
    if (highlightTimerRef.current) {
      clearTimeout(highlightTimerRef.current)
      highlightTimerRef.current = null
    }
    if (highlightedElementRef.current && highlightedElementRef.current !== el) {
      highlightedElementRef.current.classList.remove('ring-2', 'ring-primary')
    }
    highlightedElementRef.current = el
    el.scrollIntoView({
      behavior: prefersReducedMotion ? 'auto' : 'smooth',
      block: 'center',
    })
    el.classList.add('ring-2', 'ring-primary')
    highlightTimerRef.current = setTimeout(() => {
      el.classList.remove('ring-2', 'ring-primary')
      if (highlightedElementRef.current === el) {
        highlightedElementRef.current = null
      }
      highlightTimerRef.current = null
    }, 2000)
  }

  return (
    <div className="rounded-none border-2 border-border bg-card shadow p-5 hover:border-ring/35 transition-colors duration-200">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <h3
          id={chartTitleId}
          className="text-sm font-semibold font-heading text-foreground"
        >
          {t('report.chart.title')}
        </h3>
        <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
          <span className="flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-none bg-primary border border-border" />
            {t('report.chart.high')}
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-none bg-warning border border-border" />
            {t('report.chart.medium')}
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-2.5 h-2.5 rounded-none bg-text-dim border border-border" />
            {t('report.chart.low')}
          </span>
        </div>
      </div>

      <div
        className="w-full"
        onMouseLeave={() => setActiveDomId(null)}
      >
        <svg
          viewBox={`0 0 ${SVG_WIDTH} ${SVG_HEIGHT}`}
          className="w-full h-auto aspect-[640/264] min-h-[184px] max-h-[280px] select-none overflow-visible"
          role="group"
          aria-labelledby={chartTitleId}
        >
          {/* Horizontal & vertical grid lines */}
          {Y_TICKS.map(tick => {
            const y = toY(tick)
            return (
              <g key={`y-${tick}`}>
                <line
                  x1={PLOT_MARGIN.left}
                  y1={y}
                  x2={PLOT_MARGIN.left + PLOT_WIDTH}
                  y2={y}
                  stroke="var(--border)"
                  strokeOpacity={0.35}
                  strokeDasharray="3 3"
                />
                <text
                  x={PLOT_MARGIN.left - 8}
                  y={y + 4}
                  textAnchor="end"
                  fontSize={12}
                  fill="var(--muted-foreground)"
                  className="font-mono tabular-nums"
                >
                  {tick}
                </text>
              </g>
            )
          })}

          {xTicks.map(tick => {
            const x = toX(tick)
            return (
              <g key={`x-${tick}`}>
                <line
                  x1={x}
                  y1={PLOT_MARGIN.top}
                  x2={x}
                  y2={PLOT_MARGIN.top + PLOT_HEIGHT}
                  stroke="var(--border)"
                  strokeOpacity={0.25}
                  strokeDasharray="3 3"
                />
                <text
                  x={x}
                  y={PLOT_MARGIN.top + PLOT_HEIGHT + 17}
                  textAnchor="middle"
                  fontSize={12}
                  fill="var(--muted-foreground)"
                  className="font-mono tabular-nums"
                >
                  {tick}
                </text>
              </g>
            )
          })}

          {/* Axes frame */}
          <line
            x1={PLOT_MARGIN.left}
            y1={PLOT_MARGIN.top}
            x2={PLOT_MARGIN.left}
            y2={PLOT_MARGIN.top + PLOT_HEIGHT}
            stroke="var(--border)"
            strokeWidth={1.5}
          />
          <line
            x1={PLOT_MARGIN.left}
            y1={PLOT_MARGIN.top + PLOT_HEIGHT}
            x2={PLOT_MARGIN.left + PLOT_WIDTH}
            y2={PLOT_MARGIN.top + PLOT_HEIGHT}
            stroke="var(--border)"
            strokeWidth={1.5}
          />

          {/* Relevance threshold reference lines (70% high, 40% medium) */}
          <line
            x1={PLOT_MARGIN.left}
            y1={toY(70)}
            x2={PLOT_MARGIN.left + PLOT_WIDTH}
            y2={toY(70)}
            stroke="var(--primary)"
            strokeDasharray="5 4"
            strokeOpacity={0.55}
            strokeWidth={1.25}
          />
          <line
            x1={PLOT_MARGIN.left}
            y1={toY(40)}
            x2={PLOT_MARGIN.left + PLOT_WIDTH}
            y2={toY(40)}
            stroke="var(--warning)"
            strokeDasharray="5 4"
            strokeOpacity={0.55}
            strokeWidth={1.25}
          />

          {/* Axis titles */}
          <text
            x={PLOT_MARGIN.left + PLOT_WIDTH / 2}
            y={SVG_HEIGHT - 6}
            textAnchor="middle"
            fontSize={13}
            fill="var(--muted-foreground)"
          >
            {t('report.chart.featureCount')}
          </text>
          <text
            x={15}
            y={PLOT_MARGIN.top + PLOT_HEIGHT / 2}
            textAnchor="middle"
            fontSize={13}
            fill="var(--muted-foreground)"
            transform={`rotate(-90 15 ${PLOT_MARGIN.top + PLOT_HEIGHT / 2})`}
          >
            {t('report.chart.relevance')}
          </text>

          {/* Active crosshair */}
          {activePoint && (
            <g pointerEvents="none">
              <line
                x1={activePoint.cx}
                y1={PLOT_MARGIN.top}
                x2={activePoint.cx}
                y2={PLOT_MARGIN.top + PLOT_HEIGHT}
                stroke="var(--foreground)"
                strokeOpacity={0.28}
                strokeDasharray="2 2"
              />
              <line
                x1={PLOT_MARGIN.left}
                y1={activePoint.cy}
                x2={PLOT_MARGIN.left + PLOT_WIDTH}
                y2={activePoint.cy}
                stroke="var(--foreground)"
                strokeOpacity={0.28}
                strokeDasharray="2 2"
              />
            </g>
          )}

          {/* Competitor scatter points (de-stacked so co-located dots are individually clickable) */}
          {orderedSvgPoints.map(point => {
            const r = getRadius(point.sources)
            const color = getColor(point.relevance)
            const isActive = activePoint?.domId === point.domId
            return (
              <g
                key={point.domId}
                data-testid="scatter-dot"
                data-competitor-name={point.name}
                className="cursor-pointer"
                onClick={() => handleClick(point)}
                onMouseEnter={() => setActiveDomId(point.domId)}
              >
                <circle cx={point.cx} cy={point.cy} r={r + 3} fill="transparent" />
                {isActive && (
                  <circle
                    cx={point.cx}
                    cy={point.cy}
                    r={r + 4}
                    fill="none"
                    stroke="var(--foreground)"
                    strokeWidth={2}
                  />
                )}
                <circle
                  cx={point.cx}
                  cy={point.cy}
                  r={r}
                  fill={color}
                  fillOpacity={isActive ? 1 : 0.88}
                  stroke="var(--border)"
                  strokeWidth={1.5}
                />
              </g>
            )
          })}
        </svg>

        {/* Dedicated zero-occlusion inspector strip below the plot */}
        {activePoint ? (
          <div
            role="status"
            data-testid="landscape-tooltip"
            className="mt-3 rounded-none border-2 border-border bg-popover px-3.5 py-2.5 shadow-sm flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2"
          >
            <div className="min-w-0">
              <p className="text-sm font-bold text-foreground truncate">
                {activePoint.name}
              </p>
              <p className="text-xs text-muted-foreground line-clamp-1">
                {activePoint.oneLiner}
              </p>
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-3 text-xs text-muted-foreground font-mono tabular-nums">
              <span>
                {t('report.chart.relevance').replace(' %', '')}:{' '}
                <span className="font-bold text-foreground">
                  {activePoint.relevance}%
                </span>
              </span>
              <span>
                {t('report.compare.features')}:{' '}
                <span className="font-bold text-foreground">
                  {activePoint.features}
                </span>
              </span>
              <span>
                {t('report.compare.sources')}:{' '}
                <span className="font-bold text-foreground">
                  {activePoint.sources}
                </span>
              </span>
            </div>
          </div>
        ) : (
          <p className="mt-3 min-h-[2.75rem] flex items-center justify-center rounded-none border-2 border-dashed border-border/60 bg-muted/20 px-3 py-2 text-xs text-muted-foreground text-center">
            {t('report.chart.clickHint')}
          </p>
        )}
      </div>

      <div className="mt-3 flex flex-wrap justify-center gap-2.5">
        {positionedPoints.map(point => {
          const isActive = activePoint?.domId === point.domId
          return (
            <Button
              key={point.domId}
              type="button"
              onClick={() => handleClick(point)}
              onMouseEnter={() => setActiveDomId(point.domId)}
              onFocus={() => setActiveDomId(point.domId)}
              onBlur={() =>
                setActiveDomId(prev => (prev === point.domId ? null : prev))
              }
              variant={isActive ? 'chipActive' : 'chip'}
              size="sm"
              className="min-h-11 px-3 py-2 text-xs normal-case tracking-normal"
              aria-label={t('report.accessibility.jumpToCompetitor', {
                name: point.name,
              })}
            >
              {point.name}
            </Button>
          )
        })}
      </div>
    </div>
  )
}
