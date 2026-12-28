import type { ComponentType } from 'react'
import type { Platform } from '@/lib/types/research'
import {
  AppStoreBrandIcon,
  BilibiliBrandIcon,
  type BrandIconProps,
  GitHubBrandIcon,
  HackerNewsBrandIcon,
  ProductHuntBrandIcon,
  RedditBrandIcon,
  TavilyBrandIcon,
  XBrandIcon,
  XiaohongshuBrandIcon,
} from './PlatformBrand'

export type { BrandIconProps }

export const platformColors: Record<Platform, string> = {
  github: 'bg-secondary text-foreground border-border',
  tavily: 'bg-primary/12 text-primary border-primary/40',
  producthunt: 'bg-destructive/12 text-destructive border-destructive/40',
  hackernews: 'bg-warning/15 text-foreground border-border',
  appstore: 'bg-primary/12 text-primary border-primary/40',
  reddit: 'bg-success/12 text-success border-success/40',
  xiaohongshu: 'bg-destructive/12 text-destructive border-destructive/40',
  bilibili: 'bg-primary/12 text-primary border-primary/40',
  x: 'bg-secondary text-foreground border-border',
}

export const PlatformIcon: Record<Platform, ComponentType<BrandIconProps>> = {
  github: GitHubBrandIcon,
  tavily: TavilyBrandIcon,
  producthunt: ProductHuntBrandIcon,
  hackernews: HackerNewsBrandIcon,
  appstore: AppStoreBrandIcon,
  reddit: RedditBrandIcon,
  xiaohongshu: XiaohongshuBrandIcon,
  bilibili: BilibiliBrandIcon,
  x: XBrandIcon,
}
