import { Marked, type TokenizerExtension, type RendererExtension } from 'marked';

import { emptyTaskExtension } from '$lib/utils/marked/empty-task-extension';
import { taskListRenderer } from '$lib/utils/marked/task-list-renderer';
import { parseNoteHref } from './links';

const escape = (value: string) =>
	value.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

const mathBlock: TokenizerExtension & RendererExtension = {
	name: 'mathBlock',
	level: 'block',
	start: (src) => src.match(/^\$\$/m)?.index,
	tokenizer(src) {
		const match = src.match(/^\$\$\n?([\s\S]+?)\n?\$\$(?:\n|$)/);
		if (match) return { type: 'mathBlock', raw: match[0], text: match[1].trim() };
	},
	renderer: (token) => `<div data-type="math-block" data-latex="${escape(token.text)}"></div>`
};

const mathInline: TokenizerExtension & RendererExtension = {
	name: 'mathInline',
	level: 'inline',
	start: (src) => src.indexOf('$'),
	tokenizer(src) {
		// No space just inside the dollars, as in Obsidian, so prices stay text.
		const match = src.match(/^\$([^\s$](?:[^$\n]*[^\s$])?)\$(?!\d)/);
		if (match) return { type: 'mathInline', raw: match[0], text: match[1] };
	},
	renderer: (token) => `<span data-type="math-inline" data-latex="${escape(token.text)}"></span>`
};

const footnoteDefinition: TokenizerExtension & RendererExtension = {
	name: 'footnoteDefinition',
	level: 'block',
	start: (src) => src.match(/^\[\^[^\]\s]+\]:/m)?.index,
	tokenizer(src) {
		const match = src.match(/^\[\^([^\]\s]+)\]:[ \t]*(.*)(?:\n|$)/);
		if (match)
			return {
				type: 'footnoteDefinition',
				raw: match[0],
				label: match[1],
				tokens: this.lexer.inlineTokens(match[2])
			};
	},
	renderer(token) {
		return `<div data-type="footnote-definition" data-label="${escape(token.label)}">${this.parser.parseInline(token.tokens!)}</div>`;
	}
};

const footnoteReference: TokenizerExtension & RendererExtension = {
	name: 'footnoteReference',
	level: 'inline',
	start: (src) => src.indexOf('[^'),
	tokenizer(src) {
		const match = src.match(/^\[\^([^\]\s]+)\]/);
		if (match) return { type: 'footnoteReference', raw: match[0], label: match[1] };
	},
	renderer: (token) =>
		`<sup data-type="footnote-reference" data-label="${escape(token.label)}">${escape(token.label)}</sup>`
};

/** Note Markdown, as the editor writes it, back into the HTML its nodes parse. */
export const notesMarked = new Marked(
	{ ...emptyTaskExtension, breaks: true, gfm: true },
	{
		extensions: [mathBlock, mathInline, footnoteDefinition, footnoteReference],
		renderer: {
			...taskListRenderer,
			blockquote({ text, tokens }) {
				// `> [!type]± title` is a callout, as in Obsidian and GitHub alerts.
				const match = text.match(/^\[!(\w+)\]([+-])?[ \t]*(.*)(?:\n|$)/);
				if (!match) return `<blockquote>${this.parser.parse(tokens)}</blockquote>`;
				const collapsed = match[2] ? ` data-collapsed="${match[2] === '-'}"` : '';
				const title = match[3] ? ` data-title="${escape(match[3])}"` : '';
				const body = notesMarked.parse(text.slice(match[0].length), { async: false }) as string;
				return `<div data-type="callout" data-callout="${escape(match[1].toLowerCase())}"${title}${collapsed}>${body || '<p></p>'}</div>`;
			},
			image({ href, text }) {
				// ![Title](/notes/...) is an embed: Obsidian's ![[...]] in standard Markdown.
				if (parseNoteHref(href))
					return `<div data-type="note-embed" data-href="${escape(href)}"><a href="${escape(href)}">${escape(text)}</a></div>`;
				return false;
			}
		}
	}
);

export const noteMarkdownToHtml = (md: string) =>
	notesMarked.parse(md ?? '', { async: false }) as string;
