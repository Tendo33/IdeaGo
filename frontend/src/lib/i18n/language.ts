import { useTranslation } from 'react-i18next'

/** The two UI languages the app ships; any `zh-*` locale maps to `zh`. */
export type UiLanguage = 'zh' | 'en'

export function toUiLanguage(language: string | undefined): UiLanguage {
  return (language ?? '').toLowerCase().trim().startsWith('zh') ? 'zh' : 'en'
}

export function useUiLanguage(): UiLanguage {
  const { i18n } = useTranslation()
  return toUiLanguage(i18n.resolvedLanguage ?? i18n.language)
}
