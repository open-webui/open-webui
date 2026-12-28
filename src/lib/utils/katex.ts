import type { renderToString as katexRenderToString } from 'katex';

type KatexRenderToString = typeof katexRenderToString;
type KatexOptions = NonNullable<Parameters<KatexRenderToString>[1]>;

export const KATEX_RENDER_OPTIONS = {
	throwOnError: false,
	output: 'html'
} as const satisfies KatexOptions;

export const KATEX_CACHE_MAX_ENTRIES = 500;
// Large enough for a long math-heavy reply (hundreds of rendered formulas) without thrashing.
export const KATEX_CACHE_MAX_CHARS = 4 * 1024 * 1024;

// Module-level singletons so KaTeX and its stylesheet are loaded at most once across components.
let katexRendererPromise: Promise<KatexRenderToString> | null = null;
let katexStylesheetPromise: Promise<void> | null = null;

export function loadKatexRenderer(): Promise<KatexRenderToString> {
	if (!katexRendererPromise) {
		katexRendererPromise = Promise.all([import('katex'), import('katex/contrib/mhchem')])
			.then(([katex]) => katex.renderToString)
			.catch((error) => {
				katexRendererPromise = null;
				throw error;
			});
	}
	return katexRendererPromise;
}

export function loadKatexStylesheet(): Promise<void> {
	if (typeof document === 'undefined') return Promise.resolve();
	if (!katexStylesheetPromise) {
		katexStylesheetPromise = import('katex/dist/katex.min.css')
			.then(() => undefined)
			.catch((error) => {
				katexStylesheetPromise = null;
				throw error;
			});
	}
	return katexStylesheetPromise;
}

class KatexRenderCache {
	private entries = new Map<string, { html: string; weight: number }>();
	private totalWeight = 0;

	get(key: string): string | undefined {
		const entry = this.entries.get(key);
		if (!entry) return undefined;
		// Refresh recency for LRU eviction.
		this.entries.delete(key);
		this.entries.set(key, entry);
		return entry.html;
	}

	set(key: string, html: string, weight: number) {
		const existing = this.entries.get(key);
		if (existing) {
			this.totalWeight -= existing.weight;
			this.entries.delete(key);
		}

		this.entries.set(key, { html, weight });
		this.totalWeight += weight;

		for (const [oldestKey, oldest] of this.entries) {
			if (
				this.entries.size <= KATEX_CACHE_MAX_ENTRIES &&
				this.totalWeight <= KATEX_CACHE_MAX_CHARS
			) {
				break;
			}
			this.entries.delete(oldestKey);
			this.totalWeight -= oldest.weight;
		}
	}

	clear() {
		this.entries.clear();
		this.totalWeight = 0;
	}
}

const katexRenderCache = new KatexRenderCache();

export function clearKatexRenderCache() {
	katexRenderCache.clear();
}

export function escapeKatexFallback(content: string): string {
	return content.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
}

/**
 * Render a formula through the shared cache. Failures are cached too, as escaped text, so a
 * non-ParseError exception (such as RangeError on deeply nested input) can never reach `{@html}` raw.
 */
export function renderKatexHtml(
	renderToString: KatexRenderToString,
	content: string,
	displayMode = false,
	options: KatexOptions = {}
): string {
	const renderOptions = {
		...KATEX_RENDER_OPTIONS,
		...options,
		displayMode
	};
	const cacheKey = `${JSON.stringify(renderOptions)}\u0000${content}`;
	const cached = katexRenderCache.get(cacheKey);
	if (cached !== undefined) return cached;

	let html: string;
	try {
		html = renderToString(content, renderOptions);
	} catch {
		html = escapeKatexFallback(content);
	}

	katexRenderCache.set(cacheKey, html, cacheKey.length + html.length);
	return html;
}

type TokenLike = {
	type?: string;
	tokens?: TokenLike[];
	items?: TokenLike[];
	header?: unknown;
	rows?: unknown;
};

export function containsMathToken(tokens: unknown): boolean {
	if (!Array.isArray(tokens)) return false;
	for (const token of tokens) {
		if (Array.isArray(token)) {
			if (containsMathToken(token)) return true;
			continue;
		}
		if (!token || typeof token !== 'object') continue;
		const node = token as TokenLike;
		if (node.type === 'inlineKatex' || node.type === 'blockKatex') return true;
		if (
			containsMathToken(node.tokens) ||
			containsMathToken(node.items) ||
			containsMathToken(node.header) ||
			containsMathToken(node.rows)
		) {
			return true;
		}
	}
	return false;
}

export function preloadKatexStylesheetForTokens(tokens: unknown, source?: string): void {
	if (katexStylesheetPromise) return;
	// Every supported math delimiter contains `$` or a backslash; skip the token walk for plain text.
	if (source !== undefined && !/[$\\]/.test(source)) return;
	if (!containsMathToken(tokens)) return;
	void loadKatexStylesheet().catch(() => {});
}
