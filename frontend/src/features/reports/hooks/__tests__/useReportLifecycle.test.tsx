import { act, renderHook, waitFor } from '@testing-library/react'
import type { NavigateFunction } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { getReportRuntimeStatus, getReportWithStatus, startAnalysis } from '@/lib/api/client'
import { useSSE } from '@/lib/api/useSSE'
import { useReportLifecycle } from '../useReportLifecycle'
import type { ResearchReport } from '@/lib/types/research'

vi.mock('@/lib/api/client', () => ({
  cancelAnalysis: vi.fn(),
  getReportWithStatus: vi.fn(),
  getReportRuntimeStatus: vi.fn(),
  isRequestAbortError: vi.fn(() => false),
  startAnalysis: vi.fn(),
}))

vi.mock('@/lib/api/useSSE', () => ({
  useSSE: vi.fn(),
}))

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

describe('useReportLifecycle', () => {
  const navigate = vi.fn() as unknown as NavigateFunction
  const reportFixture: ResearchReport = {
    id: 'r-ready',
    query: 'Niche AI assistant for legal teams',
    intent: {
      keywords_en: ['ai', 'assistant'],
      keywords_zh: [],
      exact_entities: [],
      comparison_anchors: [],
      search_goal: 'validate',
      app_type: 'web',
      target_scenario: 'legal workflow',
      output_language: 'en',
      search_queries: [],
      cache_key: 'use-report-lifecycle',
    },
    source_results: [],
    competitors: [],
    pain_signals: [],
    commercial_signals: [],
    whitespace_opportunities: [],
    opportunity_score: {
      pain_intensity: 0,
      solution_gap: 0,
      commercial_intent: 0,
      freshness: 0,
      competition_density: 0,
      score: 0,
    },
    market_summary: 'summary',
    go_no_go: 'go',
    recommendation_type: 'go',
    differentiation_angles: [],
    confidence: {
      sample_size: 0,
      source_coverage: 0,
      source_success_rate: 0,
      source_diversity: 0,
      evidence_density: 0,
      recency_score: 0,
      degradation_penalty: 0,
      contradiction_penalty: 0,
      reasons: [],
      freshness_hint: 'Fresh',
      score: 0,
    },
    evidence_summary: {
      top_evidence: [],
      evidence_items: [],
      category_counts: {},
      source_platforms: [],
      freshness_distribution: {},
      degraded_sources: [],
      uncertainty_notes: [],
    },
    cost_breakdown: {
      llm_calls: 0,
      llm_retries: 0,
      endpoint_failovers: 0,
      source_calls: 0,
      pipeline_latency_ms: 0,
      tokens_prompt: 0,
      tokens_completion: 0,
    },
    report_meta: {
      llm_fault_tolerance: {
        fallback_used: false,
        endpoints_tried: ['primary'],
        last_error_class: '',
      },
      quality_warnings: [],
    },
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
  }

  beforeEach(() => {
    vi.clearAllMocks()
    vi.useRealTimers()
    vi.mocked(useSSE).mockReturnValue({
      events: [],
      isComplete: false,
      isReconnecting: false,
      error: null,
      cancelled: null,
      reconnectAttempts: 0,
      lastFailureReason: null,
      retry: vi.fn(),
    })
  })

  it('resolves missing report into failed runtime status', async () => {
    vi.mocked(getReportWithStatus).mockResolvedValue({ status: 'missing' })
    vi.mocked(getReportRuntimeStatus).mockResolvedValue({
      status: 'failed',
      report_id: 'r-failed',
      error_code: 'PIPELINE_FAILURE',
      message: 'Pipeline failed. Please retry.',
      query: 'Find AI meeting assistant',
    })

    const { result } = renderHook(() => useReportLifecycle('r-failed', navigate, { createAnalysis: startAnalysis }))

    await waitFor(() => {
      expect(result.current.loadPhase).toBe('ready')
      expect(result.current.runtimeStatus?.status).toBe('failed')
    })
    expect(result.current.loadErrorKind).toBe('runtime')
    expect(result.current.loadError).toBe('Pipeline failed. Please retry.')
  })

  it('supports retry from cancelled runtime status after refresh', async () => {
    vi.mocked(getReportWithStatus).mockResolvedValue({ status: 'missing' })
    vi.mocked(getReportRuntimeStatus).mockResolvedValue({
      status: 'cancelled',
      report_id: 'r-cancelled',
      error_code: 'PIPELINE_CANCELLED',
      message: 'Analysis cancelled by user',
      query: 'Local food delivery startup',
    })
    vi.mocked(startAnalysis).mockResolvedValue({ report_id: 'r-retry' })

    const { result } = renderHook(() => useReportLifecycle('r-cancelled', navigate, { createAnalysis: startAnalysis }))

    await waitFor(() => {
      expect(result.current.runtimeStatus?.status).toBe('cancelled')
    })

    act(() => {
      result.current.retryCurrentQuery()
    })

    await waitFor(() => {
      expect(startAnalysis).toHaveBeenCalledWith('Local food delivery startup')
      expect(navigate).toHaveBeenCalledWith('/reports/r-retry')
    })
  })

  it('falls back to the home route when restart is requested without a recoverable query', async () => {
    vi.mocked(getReportWithStatus).mockResolvedValue({ status: 'missing' })
    vi.mocked(getReportRuntimeStatus).mockResolvedValue({
      status: 'failed',
      report_id: 'r-failed-no-query',
      error_code: 'PIPELINE_FAILURE',
      message: 'Pipeline failed.',
      query: null,
    })

    const { result } = renderHook(() => useReportLifecycle('r-failed-no-query', navigate, { createAnalysis: startAnalysis }))

    await waitFor(() => {
      expect(result.current.runtimeStatus?.status).toBe('failed')
    })

    act(() => {
      result.current.retryCurrentQuery()
    })

    expect(startAnalysis).not.toHaveBeenCalled()
    expect(navigate).toHaveBeenCalledWith('/', { replace: true })
  })

  it('polls runtime status when stream completes but report is still missing', async () => {
    vi.mocked(useSSE).mockReturnValue({
      events: [],
      isComplete: true,
      isReconnecting: false,
      error: null,
      cancelled: null,
      reconnectAttempts: 0,
      lastFailureReason: null,
      retry: vi.fn(),
    })

    vi.mocked(getReportWithStatus)
      .mockResolvedValueOnce({ status: 'processing' })
      .mockResolvedValueOnce({ status: 'missing' })
      .mockResolvedValueOnce({ status: 'ready', report: reportFixture })
    vi.mocked(getReportRuntimeStatus)
      .mockResolvedValueOnce({
        status: 'processing',
        report_id: 'r-ready',
        query: reportFixture.query,
      })
      .mockResolvedValueOnce({
        status: 'complete',
        report_id: 'r-ready',
        query: reportFixture.query,
      })

    const { result } = renderHook(() => useReportLifecycle('r-ready', navigate, { createAnalysis: startAnalysis }))

    await waitFor(() => {
      expect(result.current.loadPhase).toBe('ready')
      expect(result.current.report?.id).toBe('r-ready')
    })

    expect(getReportRuntimeStatus).toHaveBeenCalledTimes(2)
  })

  it('marks complete-but-unavailable reports as terminal and restartable', async () => {
    vi.mocked(useSSE).mockReturnValue({
      events: [],
      isComplete: true,
      isReconnecting: false,
      error: null,
      cancelled: null,
      reconnectAttempts: 0,
      lastFailureReason: null,
      retry: vi.fn(),
    })

    vi.mocked(getReportWithStatus)
      .mockResolvedValueOnce({ status: 'processing' })
      .mockResolvedValueOnce({ status: 'missing' })
      .mockResolvedValue({ status: 'missing' })
    vi.mocked(getReportRuntimeStatus)
      .mockResolvedValueOnce({
        status: 'complete',
        report_id: 'r-unavailable',
        query: 'AI assistant for dentists',
      })
      .mockResolvedValueOnce({
        status: 'complete',
        report_id: 'r-unavailable',
        query: 'AI assistant for dentists',
      })
      .mockResolvedValueOnce({
        status: 'complete',
        report_id: 'r-unavailable',
        query: 'AI assistant for dentists',
      })
    vi.mocked(startAnalysis).mockResolvedValue({ report_id: 'r-regenerated' })

    const { result } = renderHook(() => useReportLifecycle('r-unavailable', navigate, { createAnalysis: startAnalysis }))

    await waitFor(() => {
      expect(result.current.loadPhase).toBe('ready')
      expect(result.current.runtimeStatus?.status).toBe('complete')
      expect(result.current.loadErrorKind).toBe('system')
    })

    act(() => {
      result.current.retryErrorState()
    })

    await waitFor(() => {
      expect(startAnalysis).toHaveBeenCalledWith('AI assistant for dentists')
      expect(navigate).toHaveBeenCalledWith('/reports/r-regenerated')
    })
  })

  it('does not retry SSE when a status refresh fails', async () => {
    const retry = vi.fn()
    vi.mocked(useSSE).mockReturnValue({
      events: [],
      isComplete: false,
      isReconnecting: false,
      error: 'Connection lost',
      cancelled: null,
      reconnectAttempts: 0,
      lastFailureReason: null,
      retry,
    })
    vi.mocked(getReportWithStatus)
      .mockResolvedValueOnce({ status: 'processing' })
      .mockRejectedValueOnce(new Error('Status fetch failed'))

    const { result } = renderHook(() => useReportLifecycle('r-processing-refresh', navigate, { createAnalysis: startAnalysis }))

    await waitFor(() => {
      expect(result.current.loadPhase).toBe('processing')
      expect(result.current.sseError).toBe('Connection lost')
    })

    act(() => {
      result.current.retryErrorState()
    })

    await waitFor(() => {
      expect(result.current.loadError).toBe('Status fetch failed')
    })
    expect(retry).not.toHaveBeenCalled()
  })

  it('keeps connection errors separate from runtime-status errors', async () => {
    vi.mocked(useSSE).mockReturnValue({
      events: [],
      isComplete: false,
      isReconnecting: false,
      error: 'Connection lost',
      cancelled: null,
      reconnectAttempts: 0,
      lastFailureReason: null,
      retry: vi.fn(),
    })
    vi.mocked(getReportWithStatus).mockResolvedValue({ status: 'processing' })

    const { result } = renderHook(() => useReportLifecycle('r-processing', navigate, { createAnalysis: startAnalysis }))

    await waitFor(() => {
      expect(result.current.sseError).toBe('Connection lost')
    })
    expect(result.current.loadError).toBeNull()
    expect(result.current.loadErrorKind).toBeNull()
  })

  it('can check persisted status after a terminal stream error without restarting analysis', async () => {
    const retryStream = vi.fn()
    vi.mocked(useSSE).mockReturnValue({
      events: [],
      isComplete: true,
      isReconnecting: false,
      error: 'Connection lost',
      cancelled: null,
      retry: retryStream,
      reconnectAttempts: 5,
      lastFailureReason: 'network down',
    })
    vi.mocked(getReportWithStatus)
      .mockResolvedValueOnce({ status: 'processing' })
      .mockResolvedValueOnce({ status: 'ready', report: reportFixture })

    const { result } = renderHook(() => useReportLifecycle('r-ready', navigate, { createAnalysis: startAnalysis }))

    await waitFor(() => {
      expect(result.current.sseError).toBe('Connection lost')
      expect(result.current.loadPhase).toBe('processing')
    })

    act(() => {
      result.current.checkCurrentStatus()
    })

    await waitFor(() => {
      expect(result.current.report?.id).toBe('r-ready')
      expect(result.current.loadPhase).toBe('ready')
    })
    expect(startAnalysis).not.toHaveBeenCalled()
    expect(retryStream).not.toHaveBeenCalled()
  })

  it('ignores duplicate restart requests while a restart is already in flight', async () => {
    const restartRequest = deferred<{ report_id: string }>()
    vi.mocked(getReportWithStatus).mockResolvedValue({ status: 'missing' })
    vi.mocked(getReportRuntimeStatus).mockResolvedValue({
      status: 'failed',
      report_id: 'r-failed-in-flight',
      error_code: 'PIPELINE_FAILURE',
      message: 'Pipeline failed.',
      query: 'AI CRM for recruiters',
    })
    vi.mocked(startAnalysis).mockReturnValue(restartRequest.promise)

    const { result } = renderHook(() => useReportLifecycle('r-failed-in-flight', navigate, { createAnalysis: startAnalysis }))

    await waitFor(() => {
      expect(result.current.runtimeStatus?.status).toBe('failed')
    })

    act(() => {
      result.current.retryCurrentQuery()
      result.current.retryCurrentQuery()
    })

    expect(startAnalysis).toHaveBeenCalledTimes(1)
    expect(result.current.isRetryingAnalysis).toBe(true)

    restartRequest.resolve({ report_id: 'r-restarted' })

    await waitFor(() => {
      expect(navigate).toHaveBeenCalledWith('/reports/r-restarted')
      expect(result.current.isRetryingAnalysis).toBe(false)
    })
  })

  it('automatically reconciles runtime status when SSE emits a server terminal error event such as PIPELINE_PROCESSING_STALE', async () => {
    vi.mocked(useSSE).mockReturnValue({
      events: [
        {
          type: 'error',
          stage: 'pipeline',
          message: 'Analysis is still marked processing but no active runtime was found. Please retry.',
          data: { report_id: 'r-stale', error_code: 'PIPELINE_PROCESSING_STALE' },
          timestamp: new Date().toISOString(),
        },
      ],
      isComplete: true,
      isReconnecting: false,
      error: 'Analysis is still marked processing but no active runtime was found. Please retry.',
      cancelled: null,
      reconnectAttempts: 0,
      lastFailureReason: null,
      retry: vi.fn(),
    })
    vi.mocked(getReportWithStatus)
      .mockResolvedValueOnce({ status: 'processing' })
      .mockResolvedValueOnce({ status: 'missing' })
    vi.mocked(getReportRuntimeStatus).mockResolvedValueOnce({
      status: 'failed',
      report_id: 'r-stale',
      error_code: 'PIPELINE_PROCESSING_STALE',
      message: 'Analysis is still marked processing but no active runtime was found. Please retry.',
      query: 'Orphaned query after restart',
    })

    const { result } = renderHook(() =>
      useReportLifecycle('r-stale', navigate, { createAnalysis: startAnalysis }),
    )

    await waitFor(() => {
      expect(result.current.loadPhase).toBe('ready')
      expect(result.current.runtimeStatus?.error_code).toBe('PIPELINE_PROCESSING_STALE')
      expect(result.current.runtimeStatus?.query).toBe('Orphaned query after restart')
    })
  })

  it('keeps extraction step active in deriveProgressModel while other sources are still scanning', async () => {
    const { deriveProgressModel } = await import('@/features/reports/model/progressModel')
    const t = ((key: string) => key) as unknown as import('i18next').TFunction
    const now = new Date().toISOString()

    const midStream = deriveProgressModel(
      [
        { type: 'source_started', stage: 'github_search', message: '', data: { platform: 'github' }, timestamp: now },
        { type: 'source_started', stage: 'reddit_search', message: '', data: { platform: 'reddit' }, timestamp: now },
        { type: 'source_completed', stage: 'github_search', message: '', data: { platform: 'github', count: 5 }, timestamp: now },
        { type: 'extraction_started', stage: 'github_extraction', message: '', data: { platform: 'github' }, timestamp: now },
        { type: 'extraction_completed', stage: 'github_extraction', message: '', data: { platform: 'github', count: 2 }, timestamp: now },
      ],
      t,
    )
    expect(midStream.steps.find(s => s.id === 'extraction')?.status).toBe('active')

    const settled = deriveProgressModel(
      [
        { type: 'source_started', stage: 'github_search', message: '', data: { platform: 'github' }, timestamp: now },
        { type: 'source_started', stage: 'reddit_search', message: '', data: { platform: 'reddit' }, timestamp: now },
        { type: 'source_completed', stage: 'github_search', message: '', data: { platform: 'github', count: 5 }, timestamp: now },
        { type: 'extraction_started', stage: 'github_extraction', message: '', data: { platform: 'github' }, timestamp: now },
        { type: 'extraction_completed', stage: 'github_extraction', message: '', data: { platform: 'github', count: 2 }, timestamp: now },
        { type: 'source_completed', stage: 'reddit_search', message: '', data: { platform: 'reddit', count: 3 }, timestamp: now },
      ],
      t,
    )
    expect(settled.steps.find(s => s.id === 'extraction')?.status).toBe('done')
  })
})
