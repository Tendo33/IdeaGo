import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import * as Sentry from '@sentry/react'
import '../styles/globals.css'
import { API_BASE, loadRuntimeConfig, type RuntimeConfig } from '@/lib/config/runtime'

/**
 * Bootstrap order matters here.
 *
 * Public config (Supabase URL / anon key, Turnstile site key, Sentry DSN) is
 * fetched from the backend rather than baked into the bundle, so one image
 * works for any deployment. Config consumers read it lazily (the Supabase
 * client is created on first use), and the app graph is still imported only
 * after the config resolves so the first render already sees final values.
 * Static imports stay limited to React, Sentry, global CSS and
 * `lib/config/runtime`; nothing that reads runtime config.
 *
 * `loadRuntimeConfig` never rejects; it falls back to build-time `VITE_*`
 * values so local `pnpm dev` and older deployments keep working.
 */
function initSentry(config: RuntimeConfig): void {
  if (!config.sentryDsn) return
  Sentry.init({
    dsn: config.sentryDsn,
    environment: config.environment,
    tracesSampleRate: 0.1,
    sendDefaultPii: false,
  })
}

async function bootstrap(): Promise<void> {
  const config = await loadRuntimeConfig(API_BASE)
  initSentry(config)

  await import('@/lib/i18n/i18n')
  const { default: App } = await import('./App')

  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}

void bootstrap()
