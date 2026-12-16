import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'
import comments from '@eslint-community/eslint-plugin-eslint-comments'
import { defineConfig, globalIgnores } from 'eslint/config'
import { readdirSync } from 'node:fs'

const TESTS = ['src/**/*.test.{ts,tsx}', 'src/**/__tests__/**']

// ADR-004: lib/ and components/ sit below features/ and app/.
const LAYERING = {
  regex: '^(@/|(\\.\\./)+)(features|app)(/|$)',
  message: 'lib/ and components/ are below features/ and app/; invert the dependency (e.g. lib/auth/token onSessionEnd).',
}
// features/ sit below app/ (the shell composes features, never the reverse).
// lib/ is the platform layer; UI pieces that need components/ belong in components/ or app/.
const LIB_BELOW_COMPONENTS = {
  regex: '^(@/|(\\.\\./)+)components(/|$)',
  message: 'lib/ must not import components/; move the UI piece to components/ or app/.',
}
const FEATURES_BELOW_APP = {
  regex: '^(@/|(\\.\\./)+)app(/|$)',
  message: 'features/ must not import app/; move shared shell pieces to components/.',
}
// Features do not import each other; the one shared piece is history's report list,
// which home shows as "recent reports".
const FEATURES = readdirSync(new URL('./src/features', import.meta.url), { withFileTypes: true })
  .filter(entry => entry.isDirectory())
  .map(entry => entry.name)
const otherFeatures = feature => ({
  // Alias imports, plus relative imports that climb into a sibling feature.
  regex: `^(@/features/|(\\.\\./)+)(?!${feature}/)(?!history/useReportsList$)(${FEATURES.join('|')})(/|$)`,
  message: 'Features must not import other features; move the shared piece to components/ or lib/.',
})
// One analysis launcher owns quota state: ReportPage -> useCreateAnalysis.
const SINGLE_LAUNCHER = {
  regex: '(^@/lib/api/|^(\\.\\.?/)+(lib/api/)?)(client|reportsClient)$',
  importNames: ['startAnalysis'],
  message: 'Start analyses through the createAnalysis passed down from ReportPage (useCreateAnalysis).',
}

const ENV_ONLY_IN_RUNTIME = {
  selector: "MemberExpression[object.type='MetaProperty'][property.name='env']",
  message: 'Read build-time env only in src/lib/config/runtime.ts.',
}
// A <button> styled with buttonVariants is <Button>; buttonVariants alone is for links.
const BUTTON_COMPONENT = {
  selector: "JSXOpeningElement[name.name='button'] CallExpression[callee.name='buttonVariants']",
  message: 'Use <Button variant size> from components/ui/Button instead of <button className={buttonVariants(...)}>.',
}

export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      ecmaVersion: 2020,
      globals: globals.browser,
    },
  },
  {
    files: ['**/*.{ts,tsx}'],
    plugins: { '@eslint-community/eslint-comments': comments },
    rules: {
      'no-warning-comments': ['error', {
        terms: ['fixme', 'hack', 'xxx', 'workaround', '临时方案', '权宜'],
        location: 'start',
      }],
      '@typescript-eslint/ban-ts-comment': ['error', {
        'ts-ignore': true,
        'ts-nocheck': true,
        'ts-expect-error': 'allow-with-description',
        minimumDescriptionLength: 10,
      }],
      '@eslint-community/eslint-comments/no-unlimited-disable': 'error',
      '@eslint-community/eslint-comments/require-description': ['error', {
        ignore: ['eslint-enable', 'eslint-env', 'exported', 'global', 'globals'],
      }],
    },
  },
  // Architecture: see docs/architecture/decisions.md (ADR-004).
  {
    files: ['src/**/*.{ts,tsx}'],
    ignores: ['src/lib/config/runtime.ts', 'src/**/*.test.{ts,tsx}', 'src/**/__tests__/**'],
    rules: {
      'no-restricted-syntax': ['error', ENV_ONLY_IN_RUNTIME, BUTTON_COMPONENT],
    },
  },
  {
    // The one place that renders a <button> with buttonVariants.
    files: ['src/components/ui/Button.tsx'],
    rules: {
      'no-restricted-syntax': ['error', ENV_ONLY_IN_RUNTIME],
    },
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    ignores: [
      'src/lib/api/core.ts',
      'src/lib/api/useSSE.ts',
      'src/lib/config/runtime.ts',
      'src/**/*.test.{ts,tsx}',
      'src/**/__tests__/**',
    ],
    rules: {
      'no-restricted-globals': ['error', {
        name: 'fetch',
        message: 'Call the backend through request()/requestJson() in src/lib/api/core.ts.',
      }],
      'no-restricted-properties': ['error', ...['window', 'globalThis', 'self'].map(object => ({
        object,
        property: 'fetch',
        message: 'Call the backend through request()/requestJson() in src/lib/api/core.ts.',
      }))],
    },
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    ignores: ['src/lib/**', 'src/components/**', 'src/features/reports/hooks/useCreateAnalysis.ts', ...TESTS],
    rules: {
      'no-restricted-imports': ['error', { patterns: [SINGLE_LAUNCHER] }],
    },
  },
  ...FEATURES.map(feature => ({
    files: [`src/features/${feature}/**/*.{ts,tsx}`],
    ignores: ['src/features/reports/hooks/useCreateAnalysis.ts', ...TESTS],
    rules: {
      'no-restricted-imports': [
        'error',
        { patterns: [SINGLE_LAUNCHER, FEATURES_BELOW_APP, otherFeatures(feature)] },
      ],
    },
  })),
  {
    files: ['src/features/reports/hooks/useCreateAnalysis.ts'],
    rules: {
      'no-restricted-imports': ['error', { patterns: [FEATURES_BELOW_APP, otherFeatures('reports')] }],
    },
  },
  {
    files: ['src/lib/**/*.{ts,tsx}', 'src/components/**/*.{ts,tsx}'],
    ignores: TESTS,
    rules: {
      'no-restricted-imports': ['error', { patterns: [LAYERING] }],
    },
  },
  {
    // Same as above plus the launcher rule; lib/api defines and re-exports startAnalysis.
    files: ['src/lib/**/*.{ts,tsx}', 'src/components/**/*.{ts,tsx}'],
    ignores: ['src/lib/api/**', ...TESTS],
    rules: {
      'no-restricted-imports': ['error', { patterns: [LAYERING, SINGLE_LAUNCHER] }],
    },
  },
  {
    // lib/ additionally sits below components/ (flat config replaces, not merges, the rule).
    files: ['src/lib/**/*.{ts,tsx}'],
    ignores: ['src/lib/api/**', ...TESTS],
    rules: {
      'no-restricted-imports': ['error', { patterns: [LAYERING, SINGLE_LAUNCHER, LIB_BELOW_COMPONENTS] }],
    },
  },
  {
    files: ['src/lib/api/**/*.{ts,tsx}'],
    ignores: TESTS,
    rules: {
      'no-restricted-imports': ['error', { patterns: [LAYERING, LIB_BELOW_COMPONENTS] }],
    },
  },
])
