import { InputRule, Node } from '@tiptap/core';

let katexLoaded: Promise<typeof import('katex').default> | null = null;
const loadKatex = () =>
	(katexLoaded ??= Promise.all([import('katex'), import('katex/dist/katex.min.css')]).then(
		([module]) => module.default
	));

/** A KaTeX formula that shows rendered and turns into its source while being edited. */
const mathView =
	(displayMode: boolean) =>
	({ node, getPos, editor }: any) => {
		const dom = document.createElement(displayMode ? 'div' : 'span');
		dom.className = displayMode ? 'math-block' : 'math-inline';
		const rendered = document.createElement(displayMode ? 'div' : 'span');
		const input: HTMLInputElement | HTMLTextAreaElement = document.createElement(
			displayMode ? 'textarea' : 'input'
		);
		input.className = 'math-source';
		input.hidden = true;
		dom.append(rendered, input);
		let current = node;

		const render = async () => {
			const latex = current.attrs.latex;
			if (!latex) {
				rendered.textContent = displayMode ? '$$ $$' : '$ $';
				return;
			}
			const katex = await loadKatex();
			rendered.innerHTML = katex.renderToString(latex, { displayMode, throwOnError: false });
		};
		const edit = () => {
			if (!editor.isEditable) return;
			input.value = current.attrs.latex;
			input.hidden = false;
			rendered.hidden = true;
			input.focus();
		};
		const commit = () => {
			if (input.hidden) return;
			input.hidden = true;
			rendered.hidden = false;
			const pos = getPos();
			if (typeof pos === 'number' && input.value !== current.attrs.latex)
				editor.view.dispatch(editor.view.state.tr.setNodeAttribute(pos, 'latex', input.value));
			editor.commands.focus();
		};
		dom.addEventListener('click', edit);
		input.addEventListener('blur', commit);
		input.addEventListener('keydown', (event: Event) => {
			if (!(event instanceof KeyboardEvent)) return;
			if (
				event.key === 'Escape' ||
				(event.key === 'Enter' && (!displayMode || event.metaKey || event.ctrlKey))
			) {
				event.preventDefault();
				commit();
			}
		});
		render();
		if (!current.attrs.latex) queueMicrotask(edit);

		return {
			dom,
			update: (updated: any) => {
				if (updated.type !== current.type) return false;
				current = updated;
				render();
				return true;
			},
			stopEvent: (event: Event) => event.target === input,
			ignoreMutation: () => true
		};
	};

const latexAttribute = {
	latex: {
		default: '',
		parseHTML: (element: HTMLElement) =>
			element.getAttribute('data-latex') ?? element.textContent ?? '',
		renderHTML: (attributes: Record<string, any>) => ({ 'data-latex': attributes.latex })
	}
};

/** `$x$` in Obsidian Markdown. */
export const MathInline = Node.create({
	name: 'mathInline',
	group: 'inline',
	inline: true,
	atom: true,
	addAttributes: () => latexAttribute,
	parseHTML: () => [{ tag: 'span[data-type="math-inline"]' }],
	renderHTML: ({ node, HTMLAttributes }) => [
		'span',
		{ 'data-type': 'math-inline', ...HTMLAttributes },
		String(node.attrs.latex)
	],
	renderText: ({ node }) => `$${node.attrs.latex}$`,
	addNodeView: () => mathView(false),
	addInputRules() {
		return [
			new InputRule({
				// No space just inside the dollars, as in Obsidian, so prices stay text.
				find: /(?:^|\s)\$([^\s$](?:[^$]*[^\s$])?)\$$/,
				handler: ({ state, range, match }) => {
					const start = range.from + match[0].indexOf('$');
					state.tr.replaceWith(start, range.to, this.type.create({ latex: match[1] }));
				}
			})
		];
	}
});

/** `$$ ... $$` in Obsidian Markdown; typing `$$ ` on an empty line starts one. */
export const MathBlock = Node.create({
	name: 'mathBlock',
	group: 'block',
	atom: true,
	addAttributes: () => latexAttribute,
	parseHTML: () => [{ tag: 'div[data-type="math-block"]' }],
	renderHTML: ({ node, HTMLAttributes }) => [
		'div',
		{ 'data-type': 'math-block', ...HTMLAttributes },
		String(node.attrs.latex)
	],
	renderText: ({ node }) => `$$\n${node.attrs.latex}\n$$`,
	addNodeView: () => mathView(true),
	addInputRules() {
		return [
			new InputRule({
				find: /^\$\$ $/,
				handler: ({ state, range }) => {
					const $from = state.doc.resolve(range.from);
					// Only on a line holding nothing else: the typed space is not in the document yet.
					if (
						$from.parent.type.name !== 'paragraph' ||
						$from.parent.content.size !== range.to - $from.start()
					)
						return null;
					state.tr.replaceWith($from.before(), $from.after(), this.type.create());
				}
			})
		];
	}
});
