import { useTranslation } from 'react-i18next'
import { Check, Monitor, Moon, Sun } from 'lucide-react'

import { useTheme, type ThemeMode } from '@/components/theme/themeContext'
import { useMenu } from '@/components/ui/useMenu'

const THEME_OPTIONS: Array<{
  mode: ThemeMode
  labelKey: string
  shortLabelKey: string
  Icon: typeof Monitor
}> = [
  { mode: 'system', labelKey: 'theme.system', shortLabelKey: 'theme.systemShort', Icon: Monitor },
  { mode: 'dark', labelKey: 'theme.dark', shortLabelKey: 'theme.darkShort', Icon: Moon },
  { mode: 'light', labelKey: 'theme.light', shortLabelKey: 'theme.lightShort', Icon: Sun },
]

export function ThemeModeMenu() {
  const { t } = useTranslation()
  const { themeMode, setThemeMode } = useTheme()
  const activeTheme = THEME_OPTIONS.find(option => option.mode === themeMode) ?? THEME_OPTIONS[0]
  const ActiveIcon = activeTheme.Icon
  const selectedIndex = Math.max(0, THEME_OPTIONS.findIndex(option => option.mode === themeMode))
  const { open, close, toggle, containerRef, triggerRef, menuRef, onTriggerKeyDown, onMenuKeyDown } = useMenu({ defaultFocus: selectedIndex })

  return (
    <div className="relative" ref={containerRef}>
      <button
        ref={triggerRef}
        type="button"
        onClick={toggle}
        onKeyDown={onTriggerKeyDown}
        className="topbar-action focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none"
        aria-label={t('theme.toggle')}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <ActiveIcon className="h-5 w-5" aria-hidden="true" />
        <span className="hidden sm:inline">{t(activeTheme.shortLabelKey)}</span>
      </button>
      {open && (
        <div
          ref={menuRef}
          role="menu"
          aria-label={t('theme.options')}
          onKeyDown={onMenuKeyDown}
          className="absolute right-0 top-full mt-2 w-48 border-2 border-border bg-background p-2 shadow z-50"
        >
          {THEME_OPTIONS.map(option => {
            const OptionIcon = option.Icon
            const selected = option.mode === themeMode
            return (
              <button
                key={option.mode}
                type="button"
                role="menuitemradio"
                aria-checked={selected}
                tabIndex={-1}
                onClick={() => {
                  setThemeMode(option.mode)
                  close()
                }}
                className={`w-full inline-flex items-center justify-between px-3 py-2 text-sm font-bold uppercase tracking-wider transition-all cursor-pointer border-2 border-transparent ${
                  selected
                    ? 'bg-primary text-primary-foreground border-border shadow-sm'
                    : 'text-muted-foreground hover:bg-muted hover:border-border hover:shadow-sm hover:text-foreground'
                }`}
              >
                <span className="inline-flex items-center gap-3">
                  <OptionIcon className="h-4 w-4" aria-hidden="true" />
                  {t(option.labelKey)}
                </span>
                {selected && <Check className="h-4 w-4" aria-hidden="true" />}
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}
