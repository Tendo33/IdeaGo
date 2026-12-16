import { createContext, useContext } from 'react'

export type ThemeMode = 'system' | 'light' | 'dark'
export type ResolvedTheme = 'light' | 'dark'

export interface ThemeState {
  /** What the user picked. */
  themeMode: ThemeMode
  /** What is applied to `<html>` after resolving `system`. */
  resolvedTheme: ResolvedTheme
  setThemeMode: (mode: ThemeMode) => void
}

export const ThemeContext = createContext<ThemeState>({
  themeMode: 'system',
  resolvedTheme: 'light',
  setThemeMode: () => {},
})

/** The one theme source; owned by `ThemeProvider`. */
export function useTheme(): ThemeState {
  return useContext(ThemeContext)
}
