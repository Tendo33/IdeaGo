import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { PlatformBadge } from '@/features/reports/components/PlatformBadge'

let activeLocale: 'en' | 'zh' = 'en'

const LABELS: Record<'en' | 'zh', Record<string, string>> = {
  en: {
    'platforms.xiaohongshu': 'Xiaohongshu',
    'platforms.bilibili': 'Bilibili',
    'platforms.x': 'X',
    'platforms.producthunt': 'Product Hunt',
    'platforms.hackernews': 'Hacker News',
  },
  zh: {
    'platforms.xiaohongshu': '小红书',
    'platforms.bilibili': 'B站',
    'platforms.x': 'X',
    'platforms.producthunt': 'Product Hunt',
    'platforms.hackernews': 'Hacker News',
  },
}

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, options?: { defaultValue?: string }) =>
      LABELS[activeLocale][key] ?? options?.defaultValue ?? key,
  }),
}))

describe('PlatformBadge', () => {
  it('renders localized brand names and monochrome brand SVGs in Chinese and English', () => {
    activeLocale = 'zh'
    const { container, rerender } = render(<PlatformBadge platform="xiaohongshu" />)

    expect(screen.getByText('小红书')).toBeInTheDocument()
    expect(screen.queryByText('xiaohongshu')).not.toBeInTheDocument()
    expect(container.querySelector('svg')).not.toBeNull()

    rerender(<PlatformBadge platform="bilibili" />)
    expect(screen.getByText('B站')).toBeInTheDocument()

    activeLocale = 'en'
    rerender(<PlatformBadge platform="xiaohongshu" />)
    expect(screen.getByText('Xiaohongshu')).toBeInTheDocument()

    rerender(<PlatformBadge platform="producthunt" />)
    expect(screen.getByText('Product Hunt')).toBeInTheDocument()
  })

  it('falls back cleanly for unknown external source strings', () => {
    activeLocale = 'en'
    render(<PlatformBadge platform="custom_source" />)
    expect(screen.getByText('custom_source')).toBeInTheDocument()
  })
})
