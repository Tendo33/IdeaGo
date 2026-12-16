import { requestJson, type RequestOptions } from './core'

export interface AdminUser {
  id: string
  display_name: string
  avatar_url: string
  bio: string
  created_at: string
  plan: string
  usage_count: number
  plan_limit: number
  role: string
  auth_provider: string
}

export interface AdminUserQuotaUpdate {
  id: string
  display_name: string
  plan: string
  usage_count: number
  plan_limit: number
  role: string
}

export interface AdminStats {
  total_users: number | null
  total_reports: number | null
  active_processing: number | null
  plan_breakdown: Record<string, number>
}

export interface PaginatedAdminUsers {
  items: AdminUser[]
  total: number
  has_next: boolean
  limit: number
  offset: number
}

export function adminListUsers(
  options: RequestOptions & { limit?: number; offset?: number; q?: string } = {},
): Promise<PaginatedAdminUsers> {
  const { limit, offset, q, ...rest } = options
  return requestJson('/admin/users', {
    query: { limit, offset, q },
    errorPrefix: 'Failed to list users',
  }, rest)
}

export function adminGetStats(options: RequestOptions = {}): Promise<AdminStats> {
  return requestJson('/admin/stats', { errorPrefix: 'Failed to load stats' }, options)
}

export function adminSetQuota(
  userId: string,
  payload: { plan_limit?: number; usage_count?: number },
  options: RequestOptions = {},
): Promise<AdminUserQuotaUpdate> {
  return requestJson(`/admin/users/${userId}/quota`, {
    method: 'PATCH',
    body: payload,
    errorPrefix: 'Failed to update quota',
  }, options)
}
