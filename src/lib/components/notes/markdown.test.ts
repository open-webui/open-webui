import { describe, expect, it } from 'vitest';
import { noteMarkdownToHtml } from './markdown';

describe('noteMarkdownToHtml', () => {
	it('keeps literal angle-bracket text instead of dropping it as HTML', () => {
		const html = noteMarkdownToHtml('Copy <file> to <host> today.');

		expect(html).toContain('Copy &lt;file&gt; to &lt;host&gt; today.');
		expect(html).not.toContain('<file>');
	});

	it('still renders markdown and note extensions', () => {
		expect(noteMarkdownToHtml('# Title')).toContain('<h1>Title</h1>');
		expect(noteMarkdownToHtml('**bold**')).toContain('<strong>bold</strong>');
		expect(noteMarkdownToHtml('$x$')).toContain('data-type="math-inline"');
	});
});
