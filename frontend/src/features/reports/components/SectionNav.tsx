import { useTranslation } from 'react-i18next'
import { useEffect, useMemo, useState } from 'react'
import { useReducedMotion } from 'framer-motion'
import { Button } from '@/components/ui/Button'

export interface SectionNavItem {
  id: string
  label: string
  count?: number
}

interface SectionNavProps {
  sections: SectionNavItem[]
  sectionIdsKey?: string
}

export function SectionNav({ sections, sectionIdsKey }: SectionNavProps) {
  const { t } = useTranslation()
  const [activeId, setActiveId] = useState<string>(sections[0]?.id ?? '')
  const [visible, setVisible] = useState(false)
  const prefersReducedMotion = useReducedMotion()
  const stableSectionIdsKey = sectionIdsKey ?? sections.map(section => section.id).join('|')
  const sectionIds = useMemo(
    () => stableSectionIdsKey.split('|').filter(Boolean),
    [stableSectionIdsKey],
  )
  const resolvedActiveId = sectionIds.includes(activeId) ? activeId : (sectionIds[0] ?? '')

  useEffect(() => {
    const sectionEls = sectionIds
      .map(id => document.getElementById(id))
      .filter((el): el is HTMLElement => el !== null)

    if (sectionEls.length === 0) return

    const observer = new IntersectionObserver(
      entries => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            setActiveId(entry.target.id)
          }
        }
      },
      { rootMargin: '-160px 0px -50% 0px', threshold: 0.1 }
    )

    for (const el of sectionEls) observer.observe(el)

    const handleScroll = () => {
      setVisible(window.scrollY > 300)
    }
    window.addEventListener('scroll', handleScroll, { passive: true })
    handleScroll()

    return () => {
      observer.disconnect()
      window.removeEventListener('scroll', handleScroll)
    }
  }, [sectionIds])

  if (!visible) return null

  const handleClick = (id: string) => {
    const el = document.getElementById(id)
    if (el) {
      setActiveId(id)
      el.scrollIntoView({ behavior: prefersReducedMotion ? 'auto' : 'smooth', block: 'start' })
    }
  }

  return (
    <div className="fixed inset-x-0 top-[5.25rem] sm:top-[5.5rem] z-40 no-print animate-fade-in px-3 sm:px-4">
      <div className="mx-auto flex max-w-5xl justify-center">
        <nav
          aria-label={t('report.sections.navigation')}
          className="flex w-fit max-w-full items-center gap-1.5 overflow-x-auto rounded-none border-2 border-border bg-card px-2 py-2 shadow"
        >
          {sections.map(s => {
            const isCurrent = resolvedActiveId === s.id
            return (
              <Button
                key={s.id}
                type="button"
                variant={isCurrent ? 'chipActive' : 'chip'}
                size="sm"
                onClick={() => handleClick(s.id)}
                className="px-3.5 py-2 text-xs sm:text-sm tracking-normal gap-1.5"
                aria-current={isCurrent ? 'location' : undefined}
              >
                <span className="whitespace-nowrap">{s.label}</span>
                {s.count !== undefined && (
                  <span
                    className={[
                      'inline-flex min-w-[1.5rem] items-center justify-center rounded-none px-1.5 py-0.5 text-xs font-mono font-bold leading-none tabular-nums',
                      isCurrent
                        ? 'bg-primary-foreground/20 text-primary-foreground'
                        : 'bg-muted text-foreground',
                    ].join(' ')}
                  >
                    {s.count}
                  </span>
                )}
              </Button>
            )
          })}
        </nav>
      </div>
    </div>
  )
}
