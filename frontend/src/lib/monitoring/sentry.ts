import type { RuntimeConfig } from '@/lib/config/runtime'

type SentryModule = typeof import('@sentry/react')

let sentryModule: SentryModule | null = null
let initInFlight = false
const MAX_QUEUED_EXCEPTIONS = 5
const pendingExceptions: Array<{ error: unknown; componentStack: string }> = []

/**
 * Lazily load and initialize `@sentry/react` only when a DSN is configured.
 * Deployments without `SENTRY_DSN` download zero bytes of the Sentry SDK.
 */
export async function initSentry(config: RuntimeConfig): Promise<void> {
  if (!config.sentryDsn) {
    pendingExceptions.length = 0
    return
  }
  initInFlight = true
  try {
    const mod = await import('@sentry/react')
    mod.init({
      dsn: config.sentryDsn,
      environment: config.environment,
      tracesSampleRate: 0.1,
      sendDefaultPii: false,
    })
    sentryModule = mod
    while (pendingExceptions.length > 0) {
      const queued = pendingExceptions.shift()!
      mod.captureException(queued.error, {
        contexts: { react: { componentStack: queued.componentStack } },
      })
    }
  } catch (error) {
    pendingExceptions.length = 0
    console.warn('Failed to initialize Sentry monitoring', error)
  } finally {
    initInFlight = false
  }
}

export function captureException(error: unknown, componentStack?: string): void {
  if (sentryModule) {
    sentryModule.captureException(error, {
      contexts: { react: { componentStack: componentStack ?? '' } },
    })
    return
  }
  if (initInFlight && pendingExceptions.length < MAX_QUEUED_EXCEPTIONS) {
    pendingExceptions.push({ error, componentStack: componentStack ?? '' })
  }
}
