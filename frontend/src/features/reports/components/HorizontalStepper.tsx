import { AlertCircle, Check, Clock, Loader2, Pause, WifiOff } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { PipelineEvent } from '@/lib/types/research'
import {
  deriveProgressModel,
  type ProgressStep,
  type ProgressStepStatus,
} from '@/features/reports/model/progressModel'

function useElapsed(running: boolean) {
  const [elapsed, setElapsed] = useState(0)

  useEffect(() => {
    if (!running) return
    const timer = setInterval(() => setElapsed(s => s + 1), 1000)
    return () => clearInterval(timer)
  }, [running])

  return elapsed
}

interface HorizontalStepperProps {
  events: PipelineEvent[]
  isReconnecting?: boolean
}

interface MacroPhase {
  id: string
  label: string
  status: ProgressStepStatus
  badge?: string
}

function aggregateSourceStatus(sourceSteps: ProgressStep[]): ProgressStepStatus {
  if (sourceSteps.length === 0) return 'pending'
  if (sourceSteps.some(step => step.status === 'active')) return 'active'
  const settled = sourceSteps.filter(
    step => step.status === 'done' || step.status === 'failed',
  )
  if (settled.length === 0) return 'pending'
  if (sourceSteps.every(step => step.status === 'failed')) return 'failed'
  if (settled.length === sourceSteps.length) return 'done'
  return 'active'
}

function PhaseStampIcon({ status }: { status: ProgressStepStatus }) {
  if (status === 'done') {
    return (
      <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center border border-border bg-foreground text-background">
        <Check className="h-3 w-3" strokeWidth={2.5} />
      </span>
    )
  }
  if (status === 'active') {
    return (
      <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center border border-primary bg-primary text-primary-foreground">
        <Loader2 className="h-3 w-3 animate-spin" strokeWidth={2.25} />
      </span>
    )
  }
  if (status === 'failed') {
    return (
      <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center border border-danger bg-danger text-primary-foreground">
        <AlertCircle className="h-3 w-3" strokeWidth={2.25} />
      </span>
    )
  }
  if (status === 'cancelled') {
    return (
      <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center border border-border bg-muted text-muted-foreground">
        <Pause className="h-3 w-3" strokeWidth={2} />
      </span>
    )
  }
  return (
    <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center border border-border/70 bg-background">
      <span className="h-1.5 w-1.5 bg-muted-foreground/50" />
    </span>
  )
}

export function HorizontalStepper({
  events,
  isReconnecting = false,
}: HorizontalStepperProps) {
  const { t } = useTranslation()
  const model = deriveProgressModel(events, t)
  const { steps } = model
  const isDone = ['done', 'failed', 'cancelled'].includes(
    steps.at(-1)?.status ?? '',
  )
  const elapsed = useElapsed(!isDone)

  const macroPhases = useMemo<MacroPhase[]>(() => {
    const byId = new Map(steps.map(step => [step.id, step]))
    const sourceSteps = steps.filter(
      step =>
        step.id !== 'intent' &&
        step.id !== 'planning' &&
        step.id !== 'extraction' &&
        step.id !== 'aggregation' &&
        step.id !== 'complete',
    )
    const aggStatus = byId.get('aggregation')?.status ?? 'pending'
    const completeStatus = byId.get('complete')?.status ?? 'pending'
    const finalStatus: ProgressStepStatus =
      completeStatus !== 'pending' ? completeStatus : aggStatus

    return [
      {
        id: 'intent',
        label: byId.get('intent')?.shortLabel ?? t('report.stepper.steps.intent.short'),
        status: byId.get('intent')?.status ?? 'pending',
      },
      {
        id: 'planning',
        label:
          byId.get('planning')?.shortLabel ?? t('report.stepper.steps.planning.short'),
        status: byId.get('planning')?.status ?? 'pending',
      },
      {
        id: 'sources',
        label: t('report.stepper.macroSources'),
        status: aggregateSourceStatus(sourceSteps),
        badge: `${model.completedSources}/${sourceSteps.length}`,
      },
      {
        id: 'extraction',
        label:
          byId.get('extraction')?.shortLabel ??
          t('report.stepper.steps.extraction.short'),
        status: byId.get('extraction')?.status ?? 'pending',
      },
      {
        id: 'synthesis',
        label:
          completeStatus === 'done'
            ? byId.get('complete')?.shortLabel ??
              t('report.stepper.steps.complete.short')
            : byId.get('aggregation')?.shortLabel ??
              t('report.stepper.steps.aggregation.short'),
        status: finalStatus,
      },
    ]
  }, [model.completedSources, steps, t])

  return (
    <div className="w-full space-y-5">
      {isReconnecting && (
        <div
          className="flex items-center gap-2.5 rounded-none border-2 border-warning bg-warning/10 px-4 py-3 text-xs font-semibold text-foreground"
          role="alert"
        >
          <WifiOff className="h-4 w-4 shrink-0 text-warning" strokeWidth={2} aria-hidden="true" />
          <span>{t('report.stepper.reconnecting')}</span>
        </div>
      )}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <p className="text-xs font-bold text-primary">
            {t('report.progress.eyebrow')}
          </p>
          <p className="text-sm sm:text-base text-muted-foreground">
            {t('report.progress.pipelineSummary')}
          </p>
        </div>

        {!isDone && (
          <div className="inline-flex self-start sm:self-auto items-center gap-2 rounded-none border-2 border-border bg-card px-3 py-1.5 font-mono text-xs font-semibold text-foreground tabular-nums">
            <Clock className="h-3.5 w-3.5 text-primary" strokeWidth={2} />
            {t('report.stepper.elapsed', { elapsed })}
          </div>
        )}
      </div>

      <ol className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
        {macroPhases.map(phase => {
          const isActive = phase.status === 'active'
          const isPhaseDone = phase.status === 'done'
          const isFailed = phase.status === 'failed'
          return (
            <li
              key={phase.id}
              className={`flex items-center justify-between gap-2 rounded-none border-2 px-3.5 py-2.5 transition-colors duration-150 min-w-0 ${
                isActive
                  ? 'border-primary bg-primary/10 text-foreground shadow-sm'
                  : isFailed
                    ? 'border-danger bg-danger/10 text-foreground'
                    : isPhaseDone
                      ? 'border-border bg-card text-foreground'
                      : 'border-border/60 bg-muted/35 text-muted-foreground'
              }`}
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <PhaseStampIcon status={phase.status} />
                <span className="truncate text-xs sm:text-sm font-semibold">
                  {phase.label}
                </span>
              </div>
              {phase.badge && (
                <span className="shrink-0 font-mono text-xs font-bold tabular-nums text-muted-foreground">
                  {phase.badge}
                </span>
              )}
            </li>
          )
        })}
      </ol>
    </div>
  )
}
