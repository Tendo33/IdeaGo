import type { Session as SupabaseSession } from '@supabase/supabase-js'
import type { AuthSession } from './AuthContext'
import { getMe, getMyProfile } from '@/lib/api/client'

/** A Supabase session we can act on: it carries an access token and a user id. */
export function isUsableSession(
  session: SupabaseSession | null | undefined,
): session is SupabaseSession {
  return Boolean(session?.access_token && session.user?.id)
}

export function toSupabaseSession(session: SupabaseSession): AuthSession {
  return {
    provider: 'supabase',
    user: {
      id: session.user.id,
      email: session.user.email ?? '',
    },
  }
}

export function shouldRecoverCookieSession(pathname: string): boolean {
  return pathname !== '/auth/callback'
}

export async function bootstrapSupabaseSession(
  getSession: () => Promise<{ data: { session: SupabaseSession | null } }>,
): Promise<SupabaseSession | null> {
  const {
    data: { session },
  } = await getSession()
  return isUsableSession(session) ? session : null
}

/** Restore a backend cookie session (LinuxDo sign-in); rejects when there is none. */
export async function recoverCookieSession(): Promise<AuthSession> {
  const me = await getMe({ allowUnauthorized: true })
  return {
    provider: 'linuxdo',
    user: { id: me.id, email: me.email ?? '' },
  }
}

export async function hydrateProfileRole(): Promise<{
  displayName: string
  role: string
}> {
  const profile = await getMyProfile()
  return {
    displayName: profile.display_name ?? '',
    role: profile.role ?? '',
  }
}
