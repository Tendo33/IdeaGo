import { useNavigate, Link, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'
import { useAuth } from '@/lib/auth/useAuth'
import { Button } from '@/components/ui/Button'
import { useMenu } from '@/components/ui/useMenu'
import { getUserDisplayName, getUserInitial } from '@/lib/auth/AuthContext'
import { truncateMiddle } from '@/lib/utils/text'
import { isPricingEnabled } from '@/lib/featureFlags'
import { LogIn, LogOut, UserCog, ShieldCheck, Crown } from 'lucide-react'

export function UserMenu() {
  const { t } = useTranslation()
  const { user, role, signOut } = useAuth()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const { open, close, toggle, containerRef, triggerRef, menuRef, onTriggerKeyDown, onMenuKeyDown } = useMenu()

  if (!user) {
    if (pathname === '/login') {
      return null
    }
    return (
      <Link
        to="/login"
        className="topbar-action bg-primary text-primary-foreground min-w-[44px] px-2 sm:px-4 focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none"
        aria-label={t('auth.signIn')}
      >
        <LogIn className="w-5 h-5 shrink-0" aria-hidden="true" />
        <span className="hidden sm:inline">{t('auth.signIn')}</span>
      </Link>
    )
  }

  const displayName = getUserDisplayName(user)
  const initial = getUserInitial(user)
  const truncatedEmail = truncateMiddle(user.email, 36)

  return (
    <div className="relative" ref={containerRef}>
      <button
        ref={triggerRef}
        type="button"
        onClick={toggle}
        onKeyDown={onTriggerKeyDown}
        className="topbar-action min-w-[44px] px-2 sm:px-4 focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none"
        aria-label={t('nav.userMenu')}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <div className="w-7 h-7 bg-primary text-primary-foreground flex items-center justify-center font-black text-sm border-2 border-border">
          {initial}
        </div>
        <span className="hidden sm:inline max-w-[140px] truncate text-sm" title={user.email}>
          {displayName}
        </span>
      </button>

      {open && (
        <div
          ref={menuRef}
          role="menu"
          aria-label={t('nav.userOptions')}
          onKeyDown={onMenuKeyDown}
          className="absolute right-0 top-full mt-2 w-56 border-2 border-border bg-background p-2 shadow z-50"
        >
          <div className="px-3 py-2 border-b-2 border-border mb-2">
            <p className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
              {t('auth.signedInAs')}
            </p>
            <p className="text-sm font-bold truncate" title={displayName}>{displayName}</p>
            <p className="text-xs text-muted-foreground truncate" title={user.email}>{truncatedEmail}</p>
          </div>

          <Link
            to="/profile"
            role="menuitem"
            tabIndex={-1}
            onClick={close}
            className="w-full inline-flex items-center gap-3 px-3 py-2 text-sm font-bold uppercase tracking-wider text-foreground border-2 border-transparent transition-all cursor-pointer hover:bg-muted hover:border-border"
          >
            <UserCog className="w-4 h-4" />
            {t('profile.title')}
          </Link>

          {isPricingEnabled() && (
            <Link
              to="/pricing"
              role="menuitem"
              tabIndex={-1}
              onClick={close}
              className="w-full inline-flex items-center gap-3 px-3 py-2 text-sm font-bold uppercase tracking-wider text-primary border-2 border-transparent transition-all cursor-pointer hover:bg-primary/10 hover:border-primary"
            >
              <Crown className="w-4 h-4" />
              {t('pricing.upgrade')}
            </Link>
          )}

          {role === 'admin' && (
            <Link
              to="/admin"
              role="menuitem"
              tabIndex={-1}
              onClick={close}
              className="w-full inline-flex items-center gap-3 px-3 py-2 text-sm font-bold uppercase tracking-wider text-foreground border-2 border-transparent transition-all cursor-pointer hover:bg-muted hover:border-border"
            >
              <ShieldCheck className="w-4 h-4" />
              {t('admin.menuLabel')}
            </Link>
          )}

          <Button
            type="button"
            variant="menuItem"
            size="sm"
            role="menuitem"
            tabIndex={-1}
            onClick={async () => {
              close()
              try {
                await signOut()
                navigate('/')
              } catch (error) {
                const message = error instanceof Error ? error.message : t('auth.signOut')
                toast.error(message)
              }
            }}
            className="justify-start gap-3 px-3 py-2 text-sm font-bold uppercase tracking-wider text-destructive hover:bg-destructive/10 hover:border-destructive hover:text-destructive"
          >
            <LogOut className="w-4 h-4" strokeWidth={2} />
            {t('auth.signOut')}
          </Button>
        </div>
      )}
    </div>
  )
}
