import { describe, expect, it } from 'vitest';

import { noteMarkdownToHtml } from './markdown';

describe('noteMarkdownToHtml', () => {
	it('escapes unknown angle-bracket placeholders instead of emitting raw HTML tags', () => {
		expect(noteMarkdownToHtml('Copy <file> to <host> today.')).toContain(
			'Copy &lt;file&gt; to &lt;host&gt; today.'
		);
		expect(noteMarkdownToHtml('Use <user-id> or </unknown>.')).toContain(
			'Use &lt;user-id&gt; or &lt;/unknown&gt;.'
		);
	});

	it('preserves known HTML tags supported by the note editor', () => {
		expect(noteMarkdownToHtml('Hello <u>world</u> and <mark>note</mark>.')).toContain(
			'Hello <u>world</u> and <mark>note</mark>.'
		);
		expect(noteMarkdownToHtml('Line 1<br>Line 2')).toContain('Line 1<br>Line 2');
	});

	it('keeps code spans containing angle brackets escaped', () => {
		expect(noteMarkdownToHtml('Run `cp <file> <dest>`.')).toContain(
			'<code>cp &lt;file&gt; &lt;dest&gt;</code>'
		);
	});
});
