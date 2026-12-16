import { afterEach, describe, expect, it, vi } from 'vitest'

const { createClient } = vi.hoisted(() => ({
  createClient: vi.fn(() => ({ auth: { marker: 'real-client' } })),
}))
vi.mock('@supabase/supabase-js', () => ({ createClient }))

import { resetRuntimeConfig, setRuntimeConfig } from '@/lib/config/runtime'
import { resetSupabaseClient, supabase } from './client'

describe('supabase client', () => {
  afterEach(() => {
    resetSupabaseClient()
    resetRuntimeConfig()
    createClient.mockClear()
  })

  it('uses runtime config installed after the module was imported', () => {
    // Regression: the client used to be created at import time, before
    // main.tsx had fetched /api/v1/config, and stayed pinned to the fallback.
    setRuntimeConfig({ supabaseUrl: 'https://p.supabase.co', supabaseAnonKey: 'anon' })

    expect(supabase.auth).toEqual({ marker: 'real-client' })
    expect(createClient).toHaveBeenCalledWith('https://p.supabase.co', 'anon')
  })

  it('creates the client once', () => {
    setRuntimeConfig({ supabaseUrl: 'https://p.supabase.co', supabaseAnonKey: 'anon' })
    void supabase.auth
    void supabase.auth
    expect(createClient).toHaveBeenCalledTimes(1)
  })
})
