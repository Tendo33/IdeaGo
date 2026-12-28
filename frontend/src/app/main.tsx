import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../styles/globals.css'
import { API_BASE, loadRuntimeConfig } from '@/lib/config/runtime'
import { initSentry } from '@/lib/monitoring/sentry'

/**
 * Bootstrap order matters here.
 *
 * Public config (Supabase URL / anon key, Turnstile site key, Sentry DSN) is
 * fetched from the backend rather than baked into the bundle, so one image
 * works for any deployment. Config consumers read it lazily (the Supabase
 * client is created on first use), and Sentry is dynamically imported in the
 * background only when `sentryDsn` is non-empty.
 *
 * `loadRuntimeConfig` never rejects; it falls back to build-time `VITE_*`
 * values so local `pnpm dev` and older deployments keep working.
 */
async function bootstrap(): Promise<void> {
  const config = await loadRuntimeConfig(API_BASE)
  void initSentry(config)

  await import('@/lib/i18n/i18n')
  const { default: App } = await import('./App')

  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}

void bootstrap()
