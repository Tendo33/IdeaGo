import { useId } from 'react'
import {
  Check,
  ChevronDown,
  Download,
  Link2,
  Printer,
  Share2,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { exportReport } from '@/lib/api/client'
import { Button } from '@/components/ui/Button'
import { buttonVariants } from '@/components/ui/buttonVariants'
import { useMenu } from '@/components/ui/useMenu'

interface DropdownProps {
  trigger: React.ReactNode
  children: React.ReactNode
}

function Dropdown({ trigger, children }: DropdownProps) {
  const menuId = useId()
  const { open, close, toggle, containerRef, triggerRef, menuRef, onTriggerKeyDown, onMenuKeyDown } = useMenu()

  return (
    <div className="relative" ref={containerRef}>
      <Button
        ref={triggerRef}
        onClick={toggle}
        onKeyDown={onTriggerKeyDown}
        variant="secondary"
        size="sm"
        className="justify-between gap-1 px-3"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
      >
        <span className="inline-flex min-w-0 items-center gap-1.5">{trigger}</span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform duration-200 ease-out ${open ? 'rotate-180' : ''}`}
          aria-hidden="true"
        />
      </Button>
      {open ? (
        <div
          id={menuId}
          role="menu"
          ref={menuRef}
          className="absolute right-0 top-[calc(100%+4px)] z-50 mt-0 w-48 rounded-none border-2 border-border bg-card py-1.5 shadow-md outline-none animate-fade-in"
          onKeyDown={onMenuKeyDown}
          onClick={event => {
            if ((event.target as HTMLElement).closest('[role="menuitem"]')) {
              close()
            }
          }}
          tabIndex={-1}
        >
          {children}
        </div>
      ) : null}
    </div>
  )
}

function DropdownItem({
  icon: Icon,
  label,
  onClick,
  href,
}: {
  icon: typeof Download
  label: string
  onClick?: () => void
  href?: string
}) {
  const itemClassName = 'w-full justify-start gap-2.5 px-3.5 text-left normal-case tracking-normal'

  if (href) {
    return (
      <a
        href={href}
        download
        className={buttonVariants({ variant: 'ghost', size: 'sm', className: itemClassName })}
        role="menuitem"
      >
        <Icon className="h-4 w-4 shrink-0" />
        {label}
      </a>
    )
  }

  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      className={itemClassName}
      onClick={onClick}
      role="menuitem"
      tabIndex={0}
    >
      <Icon className="h-4 w-4 shrink-0" />
      {label}
    </Button>
  )
}

interface ReportHeaderActionsMenuProps {
  reportId: string
  copied: boolean
  onCopyLink: () => void
}

export function ReportHeaderActionsMenu({
  reportId,
  copied,
  onCopyLink,
}: ReportHeaderActionsMenuProps) {
  const { t } = useTranslation()

  return (
    <div className="no-print mt-2 flex w-full shrink-0 items-center gap-2 md:mt-0 md:w-auto">
      <Dropdown
        trigger={
          <>
            <Share2 className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span className="hidden sm:inline">{t('report.header.share')}</span>
          </>
        }
      >
        <DropdownItem
          icon={copied ? Check : Link2}
          label={copied ? t('report.header.copied') : t('report.header.copyLink')}
          onClick={onCopyLink}
        />
      </Dropdown>
      <Dropdown
        trigger={
          <>
            <Download className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span className="hidden sm:inline">{t('report.header.export')}</span>
          </>
        }
      >
        <DropdownItem
          icon={Download}
          label={t('report.header.markdown')}
          onClick={() => exportReport(reportId)}
        />
        <DropdownItem
          icon={Printer}
          label={t('report.header.print')}
          onClick={() => window.print()}
        />
      </Dropdown>
    </div>
  )
}
