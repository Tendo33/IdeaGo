import { useTranslation } from 'react-i18next'
import { toUiLanguage } from '@/lib/i18n/language'

function languageCode(language: string | undefined): string {
  const [code] = (language ?? '').toLowerCase().split('-')
  return code || 'en'
}

function languageDisplayName(language: string, uiLanguage: string): string {
  try {
    const names = new Intl.DisplayNames([languageCode(uiLanguage)], { type: 'language' })
    return names.of(languageCode(language)) ?? languageCode(language).toUpperCase()
  } catch {
    return languageCode(language).toUpperCase()
  }
}

/** Top-bar EN/ZH switch shared by the app shell and the landing page. */
export function LanguageToggle() {
  const { t, i18n } = useTranslation()
  const currentLanguage = i18n.resolvedLanguage ?? i18n.language ?? 'en'
  const isChinese = toUiLanguage(currentLanguage) === 'zh'
  const nextLanguage = isChinese ? 'en' : 'zh'

  return (
    <button
      onClick={() => i18n.changeLanguage(nextLanguage)}
      className="topbar-action min-w-[44px] px-2 sm:px-4 focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none"
      aria-label={t('app.switchToLanguage', { language: languageDisplayName(nextLanguage, currentLanguage) })}
    >
      {isChinese ? 'EN' : 'ZH'}
    </button>
  )
}
