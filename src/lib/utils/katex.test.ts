import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
	KATEX_CACHE_MAX_ENTRIES,
	clearKatexRenderCache,
	containsMathToken,
	escapeKatexFallback,
	loadKatexRenderer,
	renderKatexHtml
} from './katex';

describe('renderKatexHtml', () => {
	beforeEach(() => {
		clearKatexRenderCache();
	});

	it('renders HTML-only output and caches by content and display mode', () => {
		const renderer = vi.fn(
			(content: string, options?: { displayMode?: boolean }) =>
				`<span>${options?.displayMode ? 'display' : 'inline'}:${content}</span>`
		);

		const inline = renderKatexHtml(renderer as any, 'x^2', false);
		const inlineAgain = renderKatexHtml(renderer as any, 'x^2', false);

		expect(inlineAgain).toBe(inline);
		expect(renderer).toHaveBeenCalledTimes(1);
		expect(renderer).toHaveBeenCalledWith(
			'x^2',
			expect.objectContaining({ displayMode: false, throwOnError: false, output: 'html' })
		);

		const display = renderKatexHtml(renderer as any, 'x^2', true);
		expect(display).toContain('display:x^2');
		expect(renderer).toHaveBeenCalledTimes(2);
	});

	it('caches escaped fallback output when rendering throws', () => {
		const renderer = vi.fn(() => {
			throw new RangeError('Maximum call stack size exceeded');
		});

		const result = renderKatexHtml(renderer as any, '<script>&', false);
		expect(result).toBe('&lt;script&gt;&amp;');
		expect(result).toBe(escapeKatexFallback('<script>&'));
		expect(renderKatexHtml(renderer as any, '<script>&', false)).toBe(result);
		expect(renderer).toHaveBeenCalledTimes(1);
	});

	it('keeps the cache bounded by entry count', () => {
		const renderer = vi.fn((content: string) => content);

		for (let i = 0; i < KATEX_CACHE_MAX_ENTRIES + 10; i++) {
			renderKatexHtml(renderer as any, `formula-${i}`, false);
		}

		expect(renderer).toHaveBeenCalledTimes(KATEX_CACHE_MAX_ENTRIES + 10);

		// The oldest entries were evicted; the newest entry is still cached.
		renderKatexHtml(renderer as any, `formula-${KATEX_CACHE_MAX_ENTRIES + 9}`, false);
		expect(renderer).toHaveBeenCalledTimes(KATEX_CACHE_MAX_ENTRIES + 10);

		renderKatexHtml(renderer as any, 'formula-0', false);
		expect(renderer).toHaveBeenCalledTimes(KATEX_CACHE_MAX_ENTRIES + 11);
	});
});

describe('shared KaTeX loader', () => {
	it('renders mhchem HTML-only output without hidden MathML or annotation', async () => {
		const renderToString = await loadKatexRenderer();
		const html = renderKatexHtml(renderToString, '\\ce{H2O}', false);
		const displayHtml = renderKatexHtml(renderToString, '\\ce{H2O}', true);

		expect(html).toContain('class="katex"');
		expect(displayHtml).toContain('class="katex-display"');
		for (const output of [html, displayHtml]) {
			expect(output).not.toContain('katex-mathml');
			expect(output).not.toContain('<math');
			expect(output).not.toContain('application/x-tex');
		}
	});
});

describe('containsMathToken', () => {
	it('finds math tokens in nested token lists', () => {
		expect(containsMathToken([{ type: 'paragraph', tokens: [{ type: 'text' }] }])).toBe(false);
		expect(
			containsMathToken([
				{
					type: 'list',
					items: [{ type: 'text', tokens: [{ type: 'inlineKatex', text: 'x' }] }]
				}
			])
		).toBe(true);
		expect(containsMathToken([{ type: 'blockKatex', text: 'x' }])).toBe(true);
		expect(
			containsMathToken([
				{
					type: 'table',
					rows: [[{ tokens: [{ type: 'inlineKatex', text: 'x' }] }]]
				}
			])
		).toBe(true);
	});
});
