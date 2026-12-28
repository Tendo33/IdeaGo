import { Globe } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge } from '@/components/ui/Badge'
import { getPlatformDisplayName, isKnownPlatform } from '@/lib/i18n/platforms'
import type { Platform } from '@/lib/types/research'
import { PlatformIcon, platformColors } from '@/components/platformIcons'

export function PlatformBadge({ platform }: { platform: Platform | string }) {
  const { t } = useTranslation()
  const known = isKnownPlatform(platform)
  const Icon = known ? PlatformIcon[platform] : Globe
  const colorClass = known ? platformColors[platform] : ''
  const label = getPlatformDisplayName(platform, t)
  return (
    <Badge
      variant="default"
      className={`text-xs normal-case tracking-normal pl-1.5 pr-2 py-0.5 whitespace-nowrap ${colorClass}`}
    >
      <Icon className="w-3.5 h-3.5 shrink-0" strokeWidth={2} />
      <span>{label}</span>
    </Badge>
  )
}
