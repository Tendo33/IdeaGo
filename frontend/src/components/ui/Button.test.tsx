import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { Badge } from './Badge'
import { buttonVariants } from './buttonVariants'

describe('buttonVariants and Badge class merging', () => {
  it('uses calmer baseline typography by default', () => {
    const classes = buttonVariants()
    expect(classes).not.toContain('uppercase')
    expect(classes).not.toContain('tracking-widest')
  })

  it('merges conflicting Tailwind utilities so caller overrides take precedence', () => {
    const signOutTokens = buttonVariants({
      variant: 'menuItem',
      size: 'sm',
      className: 'justify-start px-3 py-2 text-sm text-destructive',
    }).split(' ')
    expect(signOutTokens).toContain('justify-start')
    expect(signOutTokens).not.toContain('justify-between')
    expect(signOutTokens).toContain('px-3')
    expect(signOutTokens).not.toContain('px-4')
    expect(signOutTokens).toContain('text-sm')
    expect(signOutTokens).not.toContain('text-xs')
    expect(signOutTokens).toContain('text-destructive')
    expect(signOutTokens).not.toContain('text-muted-foreground')

    const ghostRowTokens = buttonVariants({
      variant: 'ghost',
      className: 'p-4 border-0 border-b-2 border-border/20',
    }).split(' ')
    expect(ghostRowTokens).toContain('p-4')
    expect(ghostRowTokens).not.toContain('px-6')
    expect(ghostRowTokens).toContain('border-border/20')
    expect(ghostRowTokens).not.toContain('border-transparent')

    render(<Badge className="normal-case tracking-normal">GitHub</Badge>)
    const badge = screen.getByText('GitHub')
    expect(badge.className).toContain('normal-case')
    expect(badge.className).not.toContain('uppercase')
  })
})
