import { InputRule, Node } from '@tiptap/core';

const labelAttribute = {
	label: {
		default: '1',
		parseHTML: (element: HTMLElement) => element.getAttribute('data-label') ?? '1',
		renderHTML: (attributes: Record<string, any>) => ({ 'data-label': attributes.label })
	}
};

/** `[^label]` in Markdown: a reference to a footnote defined elsewhere on the page. */
export const FootnoteReference = Node.create({
	name: 'footnoteReference',
	group: 'inline',
	inline: true,
	atom: true,
	addAttributes: () => labelAttribute,
	parseHTML: () => [{ tag: 'sup[data-type="footnote-reference"]' }],
	renderHTML: ({ node, HTMLAttributes }) => [
		'sup',
		{ 'data-type': 'footnote-reference', class: 'footnote-reference', ...HTMLAttributes },
		String(node.attrs.label)
	],
	renderText: ({ node }) => `[^${node.attrs.label}]`,
	addInputRules() {
		return [
			new InputRule({
				find: /\[\^([^\]\s]+)\]$/,
				handler: ({ state, range, match }) => {
					// At the start of a line it is a definition; that rule waits for the colon.
					if (range.from === state.doc.resolve(range.from).start()) return null;
					state.tr.replaceWith(range.from, range.to, this.type.create({ label: match[1] }));
				}
			})
		];
	}
});

/** `[^label]: text` in Markdown: the footnote's text. */
export const FootnoteDefinition = Node.create({
	name: 'footnoteDefinition',
	group: 'block',
	content: 'inline*',
	addAttributes: () => labelAttribute,
	parseHTML: () => [{ tag: 'div[data-type="footnote-definition"]' }],
	renderHTML: ({ HTMLAttributes }) => [
		'div',
		{ 'data-type': 'footnote-definition', class: 'footnote-definition', ...HTMLAttributes },
		0
	],
	addInputRules() {
		return [
			new InputRule({
				find: /^\[\^([^\]\s]+)\]: $/,
				handler: ({ state, range, match }) => {
					const $from = state.doc.resolve(range.from);
					if ($from.parent.type.name !== 'paragraph') return null;
					state.tr
						.delete(range.from, range.to)
						.setBlockType(range.from, range.from, this.type, { label: match[1] });
				}
			})
		];
	}
});
