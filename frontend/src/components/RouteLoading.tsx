import { useTranslation } from 'react-i18next'

/** Full-page placeholder while a route chunk or the auth session loads. */
export function RouteLoading() {
  const { t } = useTranslation()
  return (
    <div className="app-shell px-4 min-h-[50vh] flex items-center justify-center">
      <div data-testid="route-loading" className="border-4 border-border bg-card px-12 py-8 text-center shadow-lg">
        <div className="w-8 h-8 bg-primary border-2 border-border mx-auto mb-4 animate-spin" />
        <p className="text-sm font-black uppercase tracking-widest text-muted-foreground">{t('loading.page')}</p>
      </div>
    </div>
  )
}
