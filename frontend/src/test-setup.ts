import '@testing-library/jest-dom/vitest'

function ensureWorkingStorage(target: 'localStorage' | 'sessionStorage'): void {
	let usable = false
	try {
		const candidate = globalThis[target]
		usable =
			Boolean(candidate) &&
			typeof candidate.getItem === 'function' &&
			typeof candidate.setItem === 'function' &&
			typeof candidate.removeItem === 'function' &&
			typeof candidate.clear === 'function'
	} catch {
		usable = false
	}
	if (usable) return

	const store = new Map<string, string>()
	const polyfill: Storage = {
		get length() {
			return store.size
		},
		clear() {
			store.clear()
		},
		getItem(key: string) {
			return store.has(key) ? store.get(key)! : null
		},
		key(index: number) {
			return Array.from(store.keys())[index] ?? null
		},
		removeItem(key: string) {
			store.delete(key)
		},
		setItem(key: string, value: string) {
			store.set(String(key), String(value))
		},
	}
	Object.defineProperty(globalThis, target, {
		value: polyfill,
		configurable: true,
		writable: true,
	})
	if (typeof window !== 'undefined') {
		Object.defineProperty(window, target, {
			value: polyfill,
			configurable: true,
			writable: true,
		})
	}
}

// Node 25+ exposes a half-initialized experimental global `localStorage` when
// `--localstorage-file` is unset, shadowing jsdom's Storage implementation.
ensureWorkingStorage('localStorage')
ensureWorkingStorage('sessionStorage')

const { default: i18n } = await import('@/lib/i18n/i18n')

class MockIntersectionObserver implements IntersectionObserver {
	readonly root: Element | Document | null = null;
	readonly rootMargin = "0px";
	readonly thresholds = [0];

	disconnect(): void {}
	observe(): void {}
	takeRecords(): IntersectionObserverEntry[] {
		return [];
	}
	unobserve(): void {}
}

if (!globalThis.IntersectionObserver) {
	globalThis.IntersectionObserver = MockIntersectionObserver;
}

void i18n.changeLanguage("en");
