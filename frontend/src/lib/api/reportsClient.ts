import type { PaginatedReportList, ReportRuntimeStatus, ResearchReport } from '../types/research'
import {
  ANALYSIS_TIMEOUT_MS,
  DEFAULT_TIMEOUT_MS,
  apiUrl,
  authHeaders,
  fetchWithTimeout,
  request,
  requestJson,
  type ListReportsOptions,
  type RequestOptions,
  throwApiError,
} from './core'

export interface StartAnalysisOptions extends RequestOptions {
  /** Skip the cache and gather fresh evidence. Consumes quota either way. */
  forceRefresh?: boolean
}

export function startAnalysis(
  query: string,
  options: StartAnalysisOptions = {},
): Promise<{ report_id: string }> {
  return requestJson('/analyze', {
    method: 'POST',
    body: { query, force_refresh: options.forceRefresh ?? false },
    errorPrefix: 'Analysis failed',
    timeoutMs: ANALYSIS_TIMEOUT_MS,
  }, options)
}

export function getReport(id: string, options: RequestOptions = {}): Promise<ResearchReport> {
  return requestJson(`/reports/${id}`, { errorPrefix: 'Report not found' }, options)
}

export type ReportFetchResult =
  | { status: 'ready'; report: ResearchReport }
  | { status: 'processing' }
  | { status: 'missing' }

export async function getReportWithStatus(
  id: string,
  options: RequestOptions = {},
): Promise<ReportFetchResult> {
  const res = await fetchWithTimeout(apiUrl(`/reports/${id}`), { headers: authHeaders() }, options, DEFAULT_TIMEOUT_MS)
  if (res.status === 202) return { status: 'processing' }
  if (res.status === 404) return { status: 'missing' }
  if (!res.ok) await throwApiError(res, 'Report not found')
  return { status: 'ready', report: await res.json() }
}

export function getReportRuntimeStatus(
  id: string,
  options: RequestOptions = {},
): Promise<ReportRuntimeStatus> {
  return requestJson(`/reports/${id}/status`, { errorPrefix: 'Failed to load report status' }, options)
}

export function listReports(options: ListReportsOptions = {}): Promise<PaginatedReportList> {
  const { limit, offset, q, ...requestOptions } = options
  return requestJson('/reports', {
    query: { limit, offset, q },
    errorPrefix: 'Failed to list reports',
  }, requestOptions)
}

export async function deleteReport(id: string, options: RequestOptions = {}): Promise<void> {
  await request(`/reports/${id}`, { method: 'DELETE', errorPrefix: 'Failed to delete report' }, options)
}

export async function cancelAnalysis(id: string, options: RequestOptions = {}): Promise<void> {
  await request(`/reports/${id}/cancel`, { method: 'DELETE', errorPrefix: 'Failed to cancel analysis' }, options)
}

export async function exportReport(id: string, options: RequestOptions = {}): Promise<void> {
  const res = await request(`/reports/${id}/export`, { errorPrefix: 'Export failed' }, options)
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `report-${id.slice(0, 8)}.md`
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

export function getStreamUrl(id: string): string {
  return apiUrl(`/reports/${id}/stream`)
}
