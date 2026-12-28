import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { Pager } from './Pager'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, options?: Record<string, unknown>) => {
      if (key === 'pager.navigation') return 'Pagination'
      if (key === 'pager.previous') return 'Previous'
      if (key === 'pager.next') return 'Next'
      if (key === 'pager.pageOfTotal') {
        return `Page ${options?.page} / ${options?.total}`
      }
      if (key === 'pager.pageOnly') {
        return `Page ${options?.page}`
      }
      return key
    },
  }),
}))

describe('Pager', () => {
  it('renders page of total with tabular-nums and disables previous on the first page', () => {
    const onPrevious = vi.fn()
    const onNext = vi.fn()

    render(
      <Pager
        pageIndex={0}
        pageSize={20}
        total={45}
        hasNextPage={true}
        onPrevious={onPrevious}
        onNext={onNext}
      />,
    )

    expect(screen.getByRole('navigation', { name: 'Pagination' })).toBeInTheDocument()
    const indicator = screen.getByText('Page 1 / 3')
    expect(indicator).toHaveClass('tabular-nums')

    const prevButton = screen.getByRole('button', { name: 'Previous' })
    const nextButton = screen.getByRole('button', { name: 'Next' })
    expect(prevButton).toBeDisabled()
    expect(nextButton).toBeEnabled()

    fireEvent.click(nextButton)
    expect(onNext).toHaveBeenCalledTimes(1)
  })

  it('disables next on the last page and disables both buttons while loading', () => {
    const onPrevious = vi.fn()
    const onNext = vi.fn()

    const { rerender } = render(
      <Pager
        pageIndex={1}
        pageSize={25}
        total={30}
        hasNextPage={false}
        onPrevious={onPrevious}
        onNext={onNext}
      />,
    )

    expect(screen.getByText('Page 2 / 2')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Previous' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()

    fireEvent.click(screen.getByRole('button', { name: 'Previous' }))
    expect(onPrevious).toHaveBeenCalledTimes(1)

    rerender(
      <Pager
        pageIndex={1}
        pageSize={25}
        total={30}
        hasNextPage={true}
        disabled={true}
        onPrevious={onPrevious}
        onNext={onNext}
      />,
    )

    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
  })

  it('falls back to page-only copy when total is omitted', () => {
    render(
      <Pager
        pageIndex={2}
        pageSize={20}
        hasNextPage={false}
        onPrevious={vi.fn()}
        onNext={vi.fn()}
      />,
    )

    expect(screen.getByText('Page 3')).toBeInTheDocument()
  })
})
