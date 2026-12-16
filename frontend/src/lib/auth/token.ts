/**
 * Module-level store for the current Supabase access token.
 *
 * Updated by AuthProvider whenever the session changes so that the API
 * client can read it synchronously.
 */

let _accessToken: string | null = null
export function setAccessToken(token: string | null): void {
  _accessToken = token
}

export function getAccessToken(): string | null {
  return _accessToken
}

/**
 * Session-end notification.
 *
 * Features that keep user-scoped client state (e.g. the history cache in
 * sessionStorage) subscribe from the app shell, so `lib/` never imports
 * `features/`.
 */
const sessionEndListeners = new Set<() => void>()

export function onSessionEnd(listener: () => void): () => void {
  sessionEndListeners.add(listener)
  return () => {
    sessionEndListeners.delete(listener)
  }
}

export function notifySessionEnd(): void {
  for (const listener of sessionEndListeners) listener()
}
