import { Globe } from 'lucide-react'
import { Badge } from '@/components/ui/Badge'
import type { Platform } from '@/lib/types/research'
import { PlatformIcon, platformColors } from './PlatformIcons'

export function PlatformBadge({ platform }: { platform: Platform }) {
  const Icon = PlatformIcon[platform] || Globe
  return (
    <Badge variant="default" className={`text-[10px] pl-1 pr-1.5 py-0.5 whitespace-nowrap ${platformColors[platform] || ''}`}>
      <Icon className="w-3 h-3" />
      {platform}
    </Badge>
  )
}
