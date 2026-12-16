import { useEffect, useRef, useState, type KeyboardEvent } from 'react'

const ITEM_SELECTOR = [
  '[role="menuitem"]:not([aria-disabled="true"])',
  '[role="menuitemradio"]:not([aria-disabled="true"])',
].join(',')

/** Which item gets focus when the menu opens: first, last, or an index (e.g. the selected option). */
export type MenuFocus = 'first' | 'last' | number

/**
 * Keyboard and dismissal behaviour for a menu button (WAI-ARIA menu pattern):
 * ArrowDown/Enter/Space open on `defaultFocus`, ArrowUp opens on the last item;
 * inside the menu Arrow keys wrap, Home/End jump, Escape closes and returns
 * focus to the trigger, Tab closes; a click outside closes. Items are found by
 * role in the DOM, so callers never count them.
 */
export function useMenu({ defaultFocus = 'first' }: { defaultFocus?: MenuFocus } = {}) {
  const [open, setOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const initialFocusRef = useRef<MenuFocus>('first')

  const getItems = () =>
    menuRef.current ? Array.from(menuRef.current.querySelectorAll<HTMLElement>(ITEM_SELECTOR)) : []

  const focusItem = (index: number) => {
    const items = getItems()
    if (items.length === 0) return
    items[(index + items.length) % items.length]?.focus()
  }

  const closeAndFocusTrigger = () => {
    setOpen(false)
    triggerRef.current?.focus()
  }

  useEffect(() => {
    if (!open) return

    const onPointerDown = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') closeAndFocusTrigger()
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)

    const items = getItems()
    const initial = initialFocusRef.current
    const index = initial === 'first' ? 0 : initial === 'last' ? items.length - 1 : initial
    items[Math.min(Math.max(index, 0), items.length - 1)]?.focus()

    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  const openMenu = (focus: MenuFocus) => {
    initialFocusRef.current = focus
    setOpen(true)
  }

  const toggle = () => {
    if (open) {
      setOpen(false)
    } else {
      openMenu(defaultFocus)
    }
  }

  const onTriggerKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === 'ArrowDown' || event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      openMenu(defaultFocus)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      openMenu('last')
    }
  }

  const onMenuKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    const items = getItems()
    // -1 when focus sits on the menu container rather than an item.
    const current = items.findIndex(item => item === document.activeElement)
    switch (event.key) {
      case 'ArrowDown':
        event.preventDefault()
        focusItem(current + 1)
        break
      case 'ArrowUp':
        event.preventDefault()
        focusItem(current < 0 ? items.length - 1 : current - 1)
        break
      case 'Home':
        event.preventDefault()
        focusItem(0)
        break
      case 'End':
        event.preventDefault()
        focusItem(items.length - 1)
        break
      case 'Escape':
        event.preventDefault()
        event.stopPropagation()
        closeAndFocusTrigger()
        break
      case 'Tab':
        setOpen(false)
        break
    }
  }

  return {
    open,
    close: () => setOpen(false),
    toggle,
    containerRef,
    triggerRef,
    menuRef,
    onTriggerKeyDown,
    onMenuKeyDown,
  }
}
