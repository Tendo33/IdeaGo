import { Button } from '@/components/ui/Button'
import * as Sentry from '@sentry/react'
import { Component, Suspense, lazy, useEffect, type ReactNode, type ErrorInfo } from 'react'
import { BrowserRouter, Routes, Route, Link, useLocation, useNavigate } from 'react-router-dom'
import { useTranslation, withTranslation, type WithTranslation } from 'react-i18next'
import { History, ArrowLeft, AlertTriangle, Crown } from 'lucide-react'
import { Toaster } from 'sonner'
import { AuthProvider } from '@/lib/auth/AuthProvider'
import { ProtectedRoute, AdminRoute } from './ProtectedRoute'
import { useAuth } from '@/lib/auth/useAuth'
import { isPricingEnabled } from '@/lib/featureFlags'
import { onSessionEnd } from '@/lib/auth/token'
import { UserMenu } from '@/features/auth/components/UserMenu'
import { clearHistoryCache } from '@/features/history/historyCache'
import { ThemeModeMenu } from '@/components/ThemeModeMenu'
import { ThemeProvider } from '@/components/theme/ThemeProvider'
import { LanguageToggle } from '@/components/LanguageToggle'
import { RouteLoading } from '@/components/RouteLoading'

// User-scoped feature state is wiped whenever the session ends. Registered in
// the shell (not the feature) so it applies even if the feature's chunk was
// never loaded in this page view.
onSessionEnd(clearHistoryCache)

const HomePage = lazy(async () => {
  const page = await import('@/features/home/HomePage')
  return { default: page.HomePage }
})

const LandingPage = lazy(async () => {
  const page = await import('@/features/landing/LandingPage')
  return { default: page.LandingPage }
})

const LoginPage = lazy(async () => {
  const page = await import('@/features/auth/LoginPage')
  return { default: page.LoginPage }
})

const AuthCallback = lazy(async () => {
  const page = await import('@/features/auth/AuthCallback')
  return { default: page.AuthCallback }
})

const ProfilePage = lazy(async () => {
  const page = await import('@/features/profile/ProfilePage')
  return { default: page.ProfilePage }
})

const PricingPage = lazy(async () => {
  const page = await import('@/features/pricing/PricingPage')
  return { default: page.PricingPage }
})

const ReportPage = lazy(async () => {
  const page = await import('@/features/reports/ReportPage')
  return { default: page.ReportPage }
})

const HistoryPage = lazy(async () => {
  const page = await import('@/features/history/HistoryPage')
  return { default: page.HistoryPage }
})

const AdminPage = lazy(async () => {
  const page = await import('@/features/admin/AdminPage')
  return { default: page.AdminPage }
})

const TermsPage = lazy(async () => {
  const page = await import('@/features/legal/TermsPage')
  return { default: page.TermsPage }
})

const PrivacyPage = lazy(async () => {
  const page = await import('@/features/legal/PrivacyPage')
  return { default: page.PrivacyPage }
})

interface ErrorBoundaryState {
  hasError: boolean
  error: Error | null
}

interface ErrorBoundaryProps extends WithTranslation {
  children: ReactNode
}

function resolveDocumentLanguage(language: string | undefined): string {
  if (!language) return 'en'
  const [normalized] = language.split('-')
  return normalized || 'en'
}

function useDocumentLanguageSync() {
  const { i18n } = useTranslation()
  const currentLanguage = i18n.resolvedLanguage ?? i18n.language

  useEffect(() => {
    document.documentElement.lang = resolveDocumentLanguage(currentLanguage)
  }, [currentLanguage])
}

class ErrorBoundaryInner extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false, error: null }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    // Sentry is initialized at bootstrap but never heard about render crashes,
    // so the errors users actually hit were invisible in production.
    Sentry.captureException(error, {
      contexts: { react: { componentStack: info.componentStack ?? '' } },
    })
    console.error('ErrorBoundary caught:', error, info)
  }

  render() {
    const { t } = this.props
    if (this.state.hasError) {
      return (
        <div className="min-h-screen px-4 py-10 bg-background text-foreground flex items-center justify-center">
          <div className="max-w-xl w-full border-4 border-destructive bg-destructive/10 p-8 md:p-12 shadow-lg shadow-destructive text-center">
            <AlertTriangle className="w-16 h-16 text-destructive mx-auto mb-6" aria-hidden="true" />
            <h1 className="text-3xl md:text-5xl font-black uppercase tracking-tighter mb-4 text-destructive break-words">
              {t('error.title')}
            </h1>
            {/* Raw exception text is for the console and Sentry, not the user. */}
            <p className="text-lg font-bold text-destructive/80 mb-8 text-left break-words">
              {t('error.fallbackMessage')}
            </p>
            <Button
              variant="destructive"
              size="lg"
              onClick={() => {
                this.setState({ hasError: false, error: null })
                window.location.href = '/'
              }}
            >
              <ArrowLeft className="w-5 h-5 mr-3" aria-hidden="true" />
              {t('error.backToHome')}
            </Button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}

const ErrorBoundary = withTranslation()(ErrorBoundaryInner)

function NotFound() {
  const navigate = useNavigate()
  const { t } = useTranslation()
  return (
    <div className="app-shell px-4 min-h-[70vh] flex items-center justify-center">
      <div className="max-w-xl w-full border-4 border-border bg-card p-8 md:p-16 shadow-lg text-center">
        <h1 className="mb-4 text-8xl font-black text-muted-foreground/30 leading-none">404</h1>
          <h2 className="mb-6 text-3xl font-black uppercase tracking-tight text-foreground break-words">{t('error.pageNotFoundTitle')}</h2>
        <p className="mb-10 text-lg font-bold text-muted-foreground break-words">{t('error.pageNotFoundMessage')}</p>
        <Button
          size="lg"
          onClick={() => navigate('/')}
        >
          <ArrowLeft className="w-5 h-5 mr-3" aria-hidden="true" />
          {t('error.backToHome')}
        </Button>
      </div>
    </div>
  )
}

function NavBar() {
  const { t } = useTranslation()
  const { user } = useAuth()
  return (
    <nav className="fixed left-0 right-0 top-0 z-50 border-b-4 border-border bg-background px-3 sm:px-4 py-4 md:px-8 flex items-center justify-between gap-2 shadow-sm no-print min-w-0">
      <Link
        to="/"
        className="inline-flex min-h-[44px] shrink-0 whitespace-nowrap items-center px-2.5 sm:px-4 py-1.5 sm:py-2 border-2 border-border font-bold uppercase tracking-widest bg-primary text-primary-foreground shadow-sm cursor-pointer focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none rounded-none hover:translate-y-[2px] hover:translate-x-[2px] hover:shadow-none transition-all text-xs sm:text-base"
      >
        {t('app.title')} {t('app.titleHighlight')}
      </Link>
      <div className="flex items-center gap-1.5 sm:gap-3 md:gap-4 shrink-0">
        <ThemeModeMenu />
        <LanguageToggle />
        {isPricingEnabled() && (
          <Link
            to="/pricing"
            className="topbar-action bg-primary text-primary-foreground min-w-[44px] px-2 sm:px-4 focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none"
            aria-label={t('pricing.title')}
          >
            <Crown className="w-5 h-5 shrink-0" aria-hidden="true" />
            <span className="hidden sm:inline">{t('pricing.title')}</span>
          </Link>
        )}
        {user && (
          <Link
            to="/reports"
            className="topbar-action bg-secondary text-secondary-foreground min-w-[44px] px-2 sm:px-4 focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none"
            aria-label={t('app.history')}
          >
            <History className="w-5 h-5 shrink-0" aria-hidden="true" />
            <span className="hidden sm:inline">{t('app.history')}</span>
          </Link>
        )}
        <UserMenu />
      </div>
    </nav>
  )
}

function HomeOrLanding() {
  const { user } = useAuth()
  return user ? <HomePage /> : <LandingPage />
}

function AppShell() {
  const { t } = useTranslation()
  const { user, loading } = useAuth()
  const { pathname } = useLocation()
  const showNavForSignedOutPublicRoute =
    pathname === '/login' ||
    pathname === '/terms' ||
    pathname === '/privacy' ||
    (isPricingEnabled() && pathname === '/pricing')
  const showNav = !loading && (user !== null || showNavForSignedOutPublicRoute)
  useDocumentLanguageSync()

  return (
    <>
      <a href="#main-content" className="skip-to-content">
        {t('app.skipToContent')}
      </a>
      {showNav && <NavBar />}
      <main
        id="main-content"
        className={`pb-16 min-h-screen bg-background text-foreground overflow-x-hidden ${showNav ? 'pt-24 sm:pt-32' : ''}`}
      >
        <Suspense fallback={<RouteLoading />}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/auth/callback" element={<AuthCallback />} />
            <Route path="/" element={<HomeOrLanding />} />
            {isPricingEnabled() && <Route path="/pricing" element={<PricingPage />} />}
            <Route path="/profile" element={<ProtectedRoute><ProfilePage /></ProtectedRoute>} />
            <Route path="/reports/:id" element={<ProtectedRoute><ReportPage /></ProtectedRoute>} />
            <Route path="/reports" element={<ProtectedRoute><HistoryPage /></ProtectedRoute>} />
            <Route path="/admin" element={<AdminRoute><AdminPage /></AdminRoute>} />
            <Route path="/terms" element={<TermsPage />} />
            <Route path="/privacy" element={<PrivacyPage />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </Suspense>
      </main>
    </>
  )
}

export default function App() {
  return (
    <ThemeProvider>
      <ErrorBoundary>
        <BrowserRouter>
          <AuthProvider>
            <AppShell />
            <Toaster
              position="bottom-right"
              toastOptions={{
                className: 'border-2 border-border bg-background text-foreground font-bold shadow-lg',
              }}
            />
          </AuthProvider>
        </BrowserRouter>
      </ErrorBoundary>
    </ThemeProvider>
  )
}
