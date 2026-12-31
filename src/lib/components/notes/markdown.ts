import { Marked, type TokenizerExtension, type RendererExtension } from 'marked';

import { emptyTaskExtension } from '$lib/utils/marked/empty-task-extension';
import { taskListRenderer } from '$lib/utils/marked/task-list-renderer';
import { parseNoteHref } from './links';

const escape = (value: string) =>
	value.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

const trimLatex = (value: string) => value.trimStart().replace(/(?<!\\)((?:\\\\)*)\s+$/, '$1');

const mathBlock: TokenizerExtension & RendererExtension = {
	name: 'mathBlock',
	level: 'block',
	start(src) {
		const index = src.search(/\n {0,3}(?:\$\$|\\\[)/);
		return index === -1 ? undefined : index + 1;
	},
	tokenizer(src) {
		const match =
			src.match(/^ {0,3}\$\$(?!\$)((?:\\[\s\S]|(?!\$\$)[^\\])*?)\$\$[ \t]*(?:\n|$)/) ??
			src.match(/^ {0,3}\\\[((?:\\[^[\]]|[^\\])*?)\\\][ \t]*(?:\n|$)/);
		if (!match) return;
		const text = trimLatex(match[1]);
		if (text || match[0].trimStart().startsWith('$$'))
			return { type: 'mathBlock', raw: match[0], text };
	},
	renderer: (token) =>
		token.text
			? `<div data-type="math-block" data-latex="${escape(token.text)}">${escape(token.text)}</div>`
			: `<p>${escape(token.raw.trim()).replace(/\n/g, '<br>')}</p>`
};

const mathInline: TokenizerExtension & RendererExtension = {
	name: 'mathInline',
	level: 'inline',
	start: (src) => src.match(/\$|\\[([]/)?.index,
	tokenizer(src, tokens) {
		const prev = tokens.at(-1);
		if (prev?.type === 'text' && /[A-Za-z0-9_$]$/.test(prev.raw)) return;
		// No space just inside the dollars, as in Obsidian, so prices stay text.
		const match =
			src.match(/^\$\$(?!\$)((?:\\[\s\S]|(?!\$\$)[^\\])*?)\$\$/) ??
			src.match(/^\\\[((?:\\[^[\]]|[^\\])*?)\\\]/) ??
			src.match(/^\\\(((?:\\[^()]|[^\\])*?)\\\)/) ??
			src.match(/^\$(?!\s)((?:\\[^\n]|[^$\\\n])+?)(?<!(?<!\\)(?:\\\\)*\s)\$(?!\d)/);
		if (!match) return;
		const text = trimLatex(match[1].replace(/\s*\n\s*/g, ' '));
		if (text || match[0].startsWith('$$')) return { type: 'mathInline', raw: match[0], text };
	},
	renderer: (token) =>
		token.text
			? `<span data-type="math-inline" data-latex="${escape(token.text)}">${escape(token.text)}</span>`
			: escape(token.raw).replace(/\n/g, '<br>')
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

const rootBlockTags = new Set([
	'p',
	'hr',
	'blockquote',
	'pre',
	'h1',
	'h2',
	'h3',
	'h4',
	'h5',
	'h6',
	'ul',
	'ol',
	'table'
]);
const blockChildTags = new Set([
	'li',
	'thead',
	'tbody',
	'tfoot',
	'tr',
	'th',
	'td',
	'colgroup',
	'col'
]);
const inlineTags = new Set(['br', 'code', 'b', 'strong', 'i', 'em', 'u', 's', 'del', 'strike']);
const voidTags = new Set(['br', 'hr', 'col', 'img']);

const htmlAttr = /\s+([a-zA-Z:_][\w.:-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
const htmlTagPattern = `<(?:\\/(?<closeName>[a-z][a-z0-9-]*)\\s*|(?<openName>[a-z][a-z0-9-]*)(?<attrs>(?:${htmlAttr.source})*)\\s*(?<selfClosing>\\/?))>`;
const htmlCommentPattern = '<!--(?!-?>)[\\s\\S]*?-->';
const htmlTag = new RegExp(`^${htmlTagPattern}`, 'i');
const htmlComment = new RegExp(`^${htmlCommentPattern}`);
const htmlAnchorTag = /^<\/?a[\s>]/i;
const blockHtmlToken = new RegExp(`${htmlCommentPattern}|${htmlTagPattern}|<(?=[a-z/?!])`, 'gi');

const isSupportedHtmlTag = (
	raw: string,
	{ block, inLink }: { block: boolean; inLink: boolean }
) => {
	const match = htmlTag.exec(raw);
	if (!match || /\n[ \t]*\n/.test(raw)) return false;
	const { closeName, openName, attrs, selfClosing } = match.groups!;
	const closing = Boolean(closeName);
	const tag = (closeName || openName).toLowerCase();
	if (closing && voidTags.has(tag)) return false;
	if (selfClosing && !voidTags.has(tag)) return false;
	if (inlineTags.has(tag) || (block && (rootBlockTags.has(tag) || blockChildTags.has(tag))))
		return true;
	if (tag === 'a' && closing) return inLink;
	if (closing || (tag !== 'a' && tag !== 'img')) return false;
	const required = tag === 'a' ? 'href' : 'src';
	for (const [, attr, doubleQuoted, singleQuoted, unquoted] of attrs.matchAll(htmlAttr)) {
		if (attr.toLowerCase() === required)
			return Boolean((doubleQuoted || singleQuoted || unquoted)?.trim());
	}
	return false;
};

/** Note Markdown, as the editor writes it, back into the HTML its nodes parse. */
export const notesMarked = new Marked(
	{ ...emptyTaskExtension, breaks: true, gfm: true },
	{
		extensions: [mathBlock, mathInline, footnoteDefinition, footnoteReference],
		tokenizer: {
			// Leave unsupported tags as text so the editor does not drop them when parsing HTML.
			html(src) {
				const trimmed = src.replace(/^ {0,3}/, '');
				if (!trimmed.startsWith('<')) return undefined;
				if (htmlComment.test(trimmed)) return false;
				const match = htmlTag.exec(trimmed);
				if (!match || /\n[ \t]*\n/.test(match[0])) return undefined;
				const { openName, selfClosing } = match.groups!;
				const tag = openName?.toLowerCase();
				return tag && rootBlockTags.has(tag) && (!selfClosing || voidTags.has(tag))
					? false
					: undefined;
			},
			tag(src) {
				const match = this.rules.inline.tag.exec(src);
				if (!match) return undefined;
				const raw = match[0];
				const keep =
					htmlComment.test(raw) ||
					isSupportedHtmlTag(raw, { block: false, inLink: this.lexer.state.inLink });
				if (keep && htmlAnchorTag.test(raw)) this.lexer.state.inLink = raw[1] !== '/';
				return {
					type: 'html',
					raw,
					inLink: this.lexer.state.inLink,
					inRawBlock: this.lexer.state.inRawBlock,
					block: false,
					text: keep ? raw : escape(raw)
				};
			}
		},
		renderer: {
			...taskListRenderer,
			html({ text, block }) {
				if (!block) return text;
				let inLink = false;
				return text.replace(blockHtmlToken, (match) => {
					if (match === '<') return '&lt;';
					if (match.startsWith('<!--')) return match;
					if (!isSupportedHtmlTag(match, { block: true, inLink })) return escape(match);
					if (htmlAnchorTag.test(match)) inLink = match[1] !== '/';
					return match;
				});
			},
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
