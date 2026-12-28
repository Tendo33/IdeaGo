import { describe, expect, it } from 'vitest'
import en from '../locales/en/translation.json'
import zh from '../locales/zh/translation.json'

// Keys built at runtime (`t(\`report.sort.${value}\`)`) cannot be found by a
// static scan; list their prefixes here.
const DYNAMIC_PREFIXES = ['home.prompt', 'platforms.', 'report.sort.', 'report.stepper.steps.']
// Subscription UI waits on the pricing decision (docs/architecture/task-pool.md D01).
const RESERVED_KEYS = new Set([
  'profile.activeSubscription',
  'profile.freePlan',
  'profile.manageSubscription',
  'profile.noSubscription',
  'profile.proPlan',
  'profile.subscription',
  'profile.upgradeToPro',
  'quota.upgradeCta',
])

type Tree = { [key: string]: string | Tree }

function flatten(tree: Tree, prefix = ''): string[] {
  return Object.entries(tree).flatMap(([key, value]) => {
    const path = prefix ? `${prefix}.${key}` : key
    return typeof value === 'string' ? [path] : flatten(value, path)
  })
}

const PLURAL_SUFFIX = /_(zero|one|two|few|many|other)$/
const enKeys = new Set(flatten(en as Tree).map(key => key.replace(PLURAL_SUFFIX, '')))
const zhKeys = new Set(flatten(zh as Tree).map(key => key.replace(PLURAL_SUFFIX, '')))

const sources = import.meta.glob<string>(
  ['/src/**/*.{ts,tsx}', '!/src/**/*.test.{ts,tsx}', '!/src/**/__tests__/**'],
  { query: '?raw', import: 'default', eager: true },
)

function staticKeysInSources(): Set<string> {
  const keys = new Set<string>()
  const call = /\bt\(\s*['"]([A-Za-z0-9_.-]+)['"]/g
  // Keys kept in config arrays, e.g. `{ labelKey: 'landing.sourceNames.github' }`.
  const literal = /['"]([a-zA-Z]+\.[A-Za-z0-9_.]+)['"]/g
  for (const source of Object.values(sources)) {
    for (const match of source.matchAll(call)) keys.add(match[1])
    for (const match of source.matchAll(literal)) {
      if (enKeys.has(match[1])) keys.add(match[1])
    }
  }
  return keys
}

describe('translations', () => {
  it('has the same keys in every locale', () => {
    expect([...enKeys].filter(key => !zhKeys.has(key))).toEqual([])
    expect([...zhKeys].filter(key => !enKeys.has(key))).toEqual([])
  })

  it('defines every key the code uses', () => {
    const missing = [...staticKeysInSources()].filter(key => !enKeys.has(key))
    expect(missing).toEqual([])
  })

  it('has no keys the code never uses', () => {
    const used = staticKeysInSources()
    const unused = [...enKeys].filter(
      key =>
        !used.has(key) &&
        !RESERVED_KEYS.has(key) &&
        !DYNAMIC_PREFIXES.some(prefix => key.startsWith(prefix)),
    )
    expect(unused).toEqual([])
  })
})
