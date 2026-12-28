import type { TFunction } from 'i18next'
import { SEARCH_PLATFORMS, type Platform } from '@/lib/types/research'

export const DEFAULT_PLATFORM_LABELS: Record<Platform, string> = {
  github: 'GitHub',
  tavily: 'Tavily',
  hackernews: 'Hacker News',
  appstore: 'App Store',
  producthunt: 'Product Hunt',
  reddit: 'Reddit',
  xiaohongshu: 'Xiaohongshu',
  bilibili: 'Bilibili',
  x: 'X',
}

export function isKnownPlatform(value: string): value is Platform {
  return (SEARCH_PLATFORMS as readonly string[]).includes(value)
}

/** Resolve localized human-readable brand name for a platform slug (never leaks raw enum). */
export function getPlatformDisplayName(
  platform: string | null | undefined,
  t?: TFunction,
): string {
  const normalized = (platform ?? '').trim().toLowerCase()
  if (!normalized) return ''
  const fallback = isKnownPlatform(normalized)
    ? DEFAULT_PLATFORM_LABELS[normalized]
    : platform!.trim()
  if (!t || !isKnownPlatform(normalized)) {
    return fallback
  }
  return t(`platforms.${normalized}`, { defaultValue: fallback })
}
