import { request, requestJson, type RequestOptions } from './core'

export interface QuotaInfo {
  usage_count: number
  plan_limit: number
  plan: string
  reset_at?: string
  error?: string
}

export interface UserProfile {
  display_name: string
  avatar_url: string
  bio: string
  created_at: string
  role?: string
}

export interface DeleteAccountResult {
  status: 'deleted'
  cleanup: {
    domain_data: string
    billing: string
    auth_identity: string
    profile: 'rolled_back' | 'restored_access_only' | 'deletion_pending' | 'rollback_failed' | 'deleted'
  }
}

export interface StartLinuxDoAuthOptions {
  redirectTo: string
  captchaToken: string
}

export interface CurrentUser {
  id: string
  email: string
}

export async function startLinuxDoAuth(
  { redirectTo, captchaToken }: StartLinuxDoAuthOptions,
  options: RequestOptions = {},
): Promise<string> {
  const data = await requestJson<{ url?: unknown }>('/auth/linuxdo/start', {
    method: 'POST',
    body: { redirect_to: redirectTo, captcha_token: captchaToken, prefetch: true },
    errorPrefix: 'LinuxDo login failed',
  }, { ...options, allowUnauthorized: true })
  const url = typeof data?.url === 'string' ? data.url.trim() : ''
  if (!url) {
    throw new Error('LinuxDo login failed: Missing authorize URL')
  }
  return url
}

export function getMe(options: RequestOptions = {}): Promise<CurrentUser> {
  return requestJson('/auth/me', { errorPrefix: 'Failed to load current user' }, options)
}

export async function logoutAuthSession(options: RequestOptions = {}): Promise<void> {
  await request('/auth/logout', { method: 'POST', errorPrefix: 'Failed to logout' }, options)
}

export function getQuotaInfo(options: RequestOptions = {}): Promise<QuotaInfo> {
  return requestJson('/auth/quota', { errorPrefix: 'Failed to load quota' }, options)
}

export function getMyProfile(options: RequestOptions = {}): Promise<UserProfile> {
  return requestJson('/auth/profile', { errorPrefix: 'Failed to load profile' }, options)
}

export function updateMyProfile(
  payload: Pick<UserProfile, 'display_name' | 'bio'>,
  options: RequestOptions = {},
): Promise<UserProfile> {
  return requestJson('/auth/profile', {
    method: 'PUT',
    body: payload,
    errorPrefix: 'Failed to update profile',
  }, options)
}

export function deleteAccount(options: RequestOptions = {}): Promise<DeleteAccountResult> {
  return requestJson('/auth/account', { method: 'DELETE', errorPrefix: 'Failed to delete account' }, options)
}
