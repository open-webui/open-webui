import { InputRule, Node } from '@tiptap/core';
import { createClassComponent } from 'svelte/legacy';

import CalloutHeader from './CalloutHeader.svelte';

// Obsidian's callout types; aliases like "tip" and "hint" are separate types there too.
export const CALLOUT_TYPES = [
	'note',
	'abstract',
	'info',
	'todo',
	'tip',
	'success',
	'question',
	'warning',
	'failure',
	'danger',
	'bug',
	'example',
	'quote'
];

/**
 * Obsidian's callout, `> [!type]± title`, which is also GitHub's alert syntax.
 * Typing `[!type] ` at the start of a quote or paragraph makes one.
 */
export default Node.create<{ context: Map<any, any> }>({
	name: 'callout',
	group: 'block',
	content: 'block+',
	defining: true,

	addAttributes() {
		return {
			type: {
				default: 'note',
				parseHTML: (element) => element.getAttribute('data-callout') || 'note',
				renderHTML: (attributes) => ({ 'data-callout': attributes.type })
			},
			title: {
				default: null,
				parseHTML: (element) => element.getAttribute('data-title'),
				renderHTML: (attributes) => (attributes.title ? { 'data-title': attributes.title } : {})
			},
			collapsed: {
				default: null,
				parseHTML: (element) => {
					const value = element.getAttribute('data-collapsed');
					return value === null ? null : value === 'true';
				},
				renderHTML: (attributes) =>
					attributes.collapsed === null ? {} : { 'data-collapsed': String(attributes.collapsed) }
			}
		};
	},

	parseHTML() {
		return [{ tag: 'div[data-type="callout"]' }];
	},

	renderHTML({ HTMLAttributes }) {
		return ['div', { 'data-type': 'callout', ...HTMLAttributes }, 0];
	},

	addOptions() {
		return { context: new Map() };
	},

	addNodeView() {
		return ({ node, getPos, editor }) => {
			const dom = document.createElement('div');
			dom.className = 'callout';
			const header = document.createElement('div');
			header.className = 'callout-header';
			header.contentEditable = 'false';
			const content = document.createElement('div');
			content.className = 'callout-content';
			dom.append(header, content);
			let current = node;
			let open = !node.attrs.collapsed;

			const set = (attrs: Record<string, any>) => {
				const pos = getPos();
				if (typeof pos !== 'number' || !editor.isEditable) return;
				editor.view.dispatch(
					editor.view.state.tr.setNodeMarkup(pos, undefined, { ...current.attrs, ...attrs })
				);
			};
			const props = () => ({
				types: CALLOUT_TYPES,
				type: CALLOUT_TYPES.includes(current.attrs.type) ? current.attrs.type : 'note',
				title: current.attrs.title,
				collapsed: editor.isEditable
					? current.attrs.collapsed
					: current.attrs.collapsed === null
						? null
						: !open,
				editable: editor.isEditable,
				onChange: set,
				// Folding is a reader's action too, so it works without edit access.
				onToggle: () => {
					if (editor.isEditable) set({ collapsed: !current.attrs.collapsed });
					else {
						open = !open;
						render();
					}
				}
			});
			const component = createClassComponent({
				component: CalloutHeader,
				target: header,
				props: props(),
				context: this.options.context
			});
			const render = () => {
				dom.setAttribute('data-callout', current.attrs.type);
				content.hidden = editor.isEditable ? !!current.attrs.collapsed : !open;
				component.$set(props());
			};
			render();

			return {
				dom,
				contentDOM: content,
				update: (updated) => {
					if (updated.type.name !== 'callout') return false;
					current = updated;
					render();
					return true;
				},
				stopEvent: (event) => header.contains(event.target as globalThis.Node),
				ignoreMutation: (mutation) => header.contains(mutation.target),
				destroy: () => component.$destroy()
			};
		};
	},

	addInputRules() {
		return [
			new InputRule({
				find: /^\[!(\w+)\]([+-])? $/,
				handler: ({ state, range, match }) => {
					const $from = state.doc.resolve(range.from);
					if ($from.parent.type.name !== 'paragraph') return null;
					const attrs = {
						type: match[1].toLowerCase(),
						collapsed: match[2] ? match[2] === '-' : null
					};
					const { tr } = state;
					tr.delete(range.from, range.to);
					const quoteDepth = $from.depth - 1;
					const quote = $from.node(quoteDepth);
					if (quoteDepth > 0 && quote.type.name === 'blockquote') {
						// `> [!note] ` already made a quote: turn the quote into the callout.
						tr.setNodeMarkup($from.before(quoteDepth), this.type, attrs);
					} else {
						const $start = tr.doc.resolve(tr.mapping.map(range.from));
						const blockRange = $start.blockRange();
						if (blockRange) tr.wrap(blockRange, [{ type: this.type, attrs }]);
					}
				}
			})
		];
	}
});
