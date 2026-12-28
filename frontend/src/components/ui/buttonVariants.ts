import { twMerge } from 'tailwind-merge'

export type ButtonVariant =
  | 'primary'
  | 'secondary'
  | 'destructive'
  | 'warning'
  | 'outline'
  | 'ghost'
  | 'chip'
  | 'chipActive'
  | 'menuItem'
  | 'menuItemActive'
  | 'link'

export type ButtonSize = 'xs' | 'sm' | 'md' | 'lg' | 'icon' | 'chip' | 'inline'

export function buttonVariants({
  variant = 'primary',
  size = 'md',
  className = '',
}: {
  variant?: ButtonVariant
  size?: ButtonSize
  className?: string
} = {}) {
  const baseClasses =
    'inline-flex items-center justify-center rounded-none font-semibold tracking-wide transition-all duration-150 ease-brutal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:bg-muted disabled:text-muted-foreground disabled:border-border disabled:shadow-none disabled:hover:bg-muted disabled:hover:text-muted-foreground disabled:hover:translate-x-0 disabled:hover:translate-y-0 disabled:hover:shadow-none shrink-0 cursor-pointer'

  const sizeClasses = {
    xs: 'px-2.5 py-1.5 text-xs min-h-[36px] [@media(pointer:coarse)]:min-h-[44px] gap-1.5',
    sm: 'px-4 py-2 text-xs min-h-[44px]',
    md: 'px-6 py-3 text-sm min-h-[44px]',
    lg: 'px-8 py-4 text-lg min-h-[56px]',
    icon: 'min-h-[44px] min-w-[44px] p-2',
    chip: 'px-3 py-1.5 text-xs min-h-[40px] [@media(pointer:coarse)]:min-h-[44px] gap-1.5',
    inline: 'px-1.5 py-1 text-xs min-h-[32px] [@media(pointer:coarse)]:min-h-[44px] gap-1.5',
  }[size]

  const variantClasses = {
    primary:
      'bg-primary text-primary-foreground border-2 border-border shadow hover:translate-x-[1px] hover:translate-y-[1px] hover:shadow-sm active:translate-x-[2px] active:translate-y-[2px] active:shadow-none focus-visible:ring-primary',
    secondary:
      'bg-background text-foreground border-2 border-border shadow hover:bg-muted hover:translate-x-[1px] hover:translate-y-[1px] hover:shadow-sm active:translate-x-[2px] active:translate-y-[2px] active:shadow-none focus-visible:ring-primary',
    destructive:
      'bg-destructive text-destructive-foreground border-2 border-destructive shadow shadow-destructive hover:translate-x-[1px] hover:translate-y-[1px] hover:shadow-sm active:translate-x-[2px] active:translate-y-[2px] active:shadow-none focus-visible:ring-destructive',
    warning:
      'bg-transparent border-2 border-warning text-warning hover:bg-warning/10 active:translate-x-[1px] active:translate-y-[1px] focus-visible:ring-warning',
    outline:
      'bg-transparent text-foreground border-2 border-border hover:bg-muted/50 active:translate-x-[1px] active:translate-y-[1px] focus-visible:ring-primary shadow-none',
    ghost:
      'bg-transparent text-muted-foreground border border-transparent hover:bg-muted hover:text-foreground active:translate-x-[1px] active:translate-y-[1px] focus-visible:ring-primary shadow-none',
    chip:
      'bg-background text-muted-foreground border-2 border-border shadow-sm hover:text-foreground hover:bg-muted active:translate-x-[1px] active:translate-y-[1px] active:shadow-none focus-visible:ring-primary',
    chipActive:
      'bg-primary text-primary-foreground border-2 border-border shadow-sm hover:bg-primary/90 hover:text-primary-foreground active:translate-x-[1px] active:translate-y-[1px] active:shadow-none focus-visible:ring-primary',
    menuItem:
      'w-full justify-between bg-transparent text-muted-foreground border-2 border-transparent hover:bg-muted hover:border-border hover:shadow-sm hover:text-foreground focus-visible:ring-primary shadow-none',
    menuItemActive:
      'w-full justify-between bg-primary text-primary-foreground border-2 border-border shadow-sm focus-visible:ring-primary',
    link:
      'bg-transparent text-primary border border-transparent underline underline-offset-4 hover:text-foreground focus-visible:ring-primary shadow-none',
  }[variant]

  return twMerge(`${baseClasses} ${sizeClasses} ${variantClasses}`, className)
}
