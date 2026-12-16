import { createClient } from '@supabase/supabase-js'
import { getRuntimeConfig } from '@/lib/config/runtime'

/**
 * Supabase browser client, created on first use.
 *
 * The URL and anon key arrive from `GET /api/v1/config` during bootstrap.
 * Building the client at module scope pinned it to whatever config existed
 * when this module was first evaluated — which, through static imports from
 * `main.tsx`, was before the fetch resolved. Deferring creation to the first
 * `supabase.auth` access makes import order irrelevant.
 */
const MISSING_SUPABASE_ENV_MESSAGE =
  'Supabase URL or anon key is missing — auth will not work.'

type SupabaseClientType = ReturnType<typeof createClient>

function createFallbackSupabaseClient(): SupabaseClientType {
  const authError = () => new Error(MISSING_SUPABASE_ENV_MESSAGE)

  return {
    auth: {
      signOut: async () => ({ error: null }),
      getSession: async () => ({ data: { session: null }, error: null }),
      onAuthStateChange: () => ({
        data: {
          subscription: {
            unsubscribe() {},
          },
        },
      }),
      signInWithOAuth: async () => ({
        data: { provider: null, url: null },
        error: authError(),
      }),
      signInWithPassword: async () => ({
        data: { user: null, session: null },
        error: authError(),
      }),
      signUp: async () => ({
        data: { user: null, session: null },
        error: authError(),
      }),
      resetPasswordForEmail: async () => ({
        data: {},
        error: authError(),
      }),
      updateUser: async () => ({
        data: { user: null },
        error: authError(),
      }),
    },
  } as unknown as SupabaseClientType
}

let client: SupabaseClientType | null = null

function resolveClient(): SupabaseClientType {
  if (client) return client
  const { supabaseUrl, supabaseAnonKey } = getRuntimeConfig()
  if (supabaseUrl && supabaseAnonKey) {
    client = createClient(supabaseUrl, supabaseAnonKey)
  } else {
    console.warn(MISSING_SUPABASE_ENV_MESSAGE)
    client = createFallbackSupabaseClient()
  }
  return client
}

/** Only `auth` is used by the app; it resolves the client lazily. */
export const supabase: Pick<SupabaseClientType, 'auth'> = {
  get auth() {
    return resolveClient().auth
  },
}

/** Test seam: forget the client so the next access re-reads runtime config. */
export function resetSupabaseClient(): void {
  client = null
}
