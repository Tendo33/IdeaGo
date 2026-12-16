import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import tseslint from 'typescript-eslint'
import comments from '@eslint-community/eslint-plugin-eslint-comments'
import { defineConfig, globalIgnores } from 'eslint/config'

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
      'no-restricted-syntax': ['error', {
        selector: "MemberExpression[object.type='MetaProperty'][property.name='env']",
        message: 'Read build-time env only in src/lib/config/runtime.ts.',
      }],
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
    },
  },
  {
    // One analysis launcher owns quota state: ReportPage -> useCreateAnalysis.
    files: ['src/features/**/*.{ts,tsx}', 'src/app/**/*.{ts,tsx}'],
    ignores: [
      'src/features/reports/hooks/useCreateAnalysis.ts',
      'src/**/*.test.{ts,tsx}',
      'src/**/__tests__/**',
    ],
    rules: {
      'no-restricted-imports': ['error', {
        paths: [{
          name: '@/lib/api/client',
          importNames: ['startAnalysis'],
          message: 'Start analyses through the createAnalysis passed down from ReportPage (useCreateAnalysis).',
        }],
      }],
    },
  },
  {
    files: ['src/lib/**/*.{ts,tsx}', 'src/components/**/*.{ts,tsx}'],
    ignores: ['src/**/*.test.{ts,tsx}', 'src/**/__tests__/**'],
    rules: {
      'no-restricted-imports': ['error', {
        patterns: [{
          regex: '^(@/|(\\.\\./)+)(features|app)(/|$)',
          message: 'lib/ and components/ are below features/ and app/; invert the dependency (e.g. lib/auth/token onSessionEnd).',
        }],
      }],
    },
  },
])
