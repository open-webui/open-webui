import { Extension, Node, mergeAttributes } from '@tiptap/core';
import { Plugin, PluginKey } from '@tiptap/pm/state';
import Suggestion from '@tiptap/suggestion';

import {
	noteHref,
	parseNoteHref,
	type NoteDirectory,
	type NoteTarget
} from '$lib/components/notes/links';

export type NoteLinkOptions = {
	directory: NoteDirectory | null;
	currentNoteId: () => string;
	onOpen: (target: NoteTarget, event: MouseEvent) => void;
	onPreview: (target: NoteTarget, element: HTMLElement) => void;
};

const targetAttributes = {
	noteId: { default: null },
	pageId: { default: null },
	blockId: { default: null }
};

const targetFromElement = (element: HTMLElement) => {
	const target = parseNoteHref(element.getAttribute('href'));
	return target ? { ...target } : false;
};

/**
 * An inline link to a note, page or block. It stores ids, not names, and shows the
 * target's current title, so renaming or moving the target never breaks it or leaves it stale.
 * `label` is an alias the writer chose, like Obsidian's [[Page|alias]].
 */
export const NoteLink = Node.create<NoteLinkOptions>({
	name: 'noteLink',
	// Above Tiptap Link's 1000, so this click handler gets note links before Link opens them in a browser tab.
	priority: 1001,
	group: 'inline',
	inline: true,
	atom: true,
	selectable: true,

	addOptions() {
		return {
			directory: null,
			currentNoteId: () => '',
			onOpen: () => {},
			onPreview: () => {}
		};
	},

	addAttributes() {
		return {
			...targetAttributes,
			label: { default: null },
			// The title when the link was made, shown if the target is gone.
			title: { default: null }
		};
	},

	parseHTML() {
		return [
			{
				tag: 'a[data-type="note-link"]',
				priority: 1000,
				getAttrs: (element) => {
					const target = targetFromElement(element);
					return target
						? {
								...target,
								label: element.getAttribute('data-label'),
								title: element.textContent
							}
						: false;
				}
			},
			{
				// Pasted URLs, links the AI writes and imported Markdown become note links.
				tag: 'a[href]',
				priority: 1000,
				getAttrs: (element) => {
					// The text was the title when written; keep it only as the fallback.
					const target = targetFromElement(element);
					return target ? { ...target, title: element.textContent } : false;
				}
			}
		];
	},

	renderHTML({ node }) {
		const text = String(linkText(this.options, node.attrs));
		return [
			'a',
			mergeAttributes({
				'data-type': 'note-link',
				href: noteHref(node.attrs as NoteTarget),
				...(node.attrs.label ? { 'data-label': node.attrs.label } : {})
			}),
			text
		];
	},

	renderText({ node }) {
		return linkText(this.options, node.attrs);
	},

	addNodeView() {
		return ({ node }) => {
			const dom = document.createElement('a');
			dom.setAttribute('data-type', 'note-link');
			dom.className = 'note-link';
			dom.contentEditable = 'false';
			let attrs = node.attrs;

			const render = () => {
				const resolved = this.options.directory?.title(
					attrs as NoteTarget,
					this.options.currentNoteId()
				);
				dom.href = noteHref(attrs as NoteTarget);
				dom.textContent = attrs.label || resolved || attrs.title || attrs.noteId;
				dom.classList.toggle('unresolved', resolved === null);
			};
			const unsubscribe = this.options.directory?.version.subscribe(render);
			render();

			// Opening happens in handleClick below; this only stops the browser following the href.
			dom.addEventListener('click', (event) => event.preventDefault());
			dom.addEventListener('mouseenter', (event) => {
				// Obsidian previews on Mod-hover in the editor, so typing never pops things up.
				if (event.metaKey || event.ctrlKey) this.options.onPreview(attrs as NoteTarget, dom);
			});

			return {
				dom,
				update: (updated) => {
					if (updated.type.name !== 'noteLink') return false;
					attrs = updated.attrs;
					render();
					return true;
				},
				destroy: () => unsubscribe?.()
			};
		};
	},

	addProseMirrorPlugins() {
		return [
			new Plugin({
				key: new PluginKey('noteLink'),
				props: {
					// Runs before Tiptap's link click handler, which opens any <a> in a new browser tab.
					handleClick: (_view, _pos, event) => {
						if (event.button !== 0) return false;
						const link = (event.target as HTMLElement).closest?.(
							'a[data-type="note-link"], .note-embed a'
						);
						const target = link && parseNoteHref(link.getAttribute('href'));
						if (!target) return false;
						event.preventDefault();
						this.options.onOpen(target, event);
						return true;
					},
					// A pasted note URL becomes a link that shows the target's title.
					handlePaste: (view, event) => {
						const text = event.clipboardData?.getData('text/plain')?.trim();
						const target = text && !/\s/.test(text) ? parseNoteHref(text) : null;
						if (!target || !/^(https?:\/\/|\/notes\/)/.test(text!)) return false;
						view.dispatch(view.state.tr.replaceSelectionWith(this.type.create(target)));
						return true;
					}
				}
			})
		];
	}
});

const linkText = (options: NoteLinkOptions, attrs: Record<string, any>) =>
	attrs.label ||
	options.directory?.title(attrs as NoteTarget, options.currentNoteId()) ||
	attrs.title ||
	attrs.noteId;

export type NoteLinkSuggestionItem = {
	target: NoteTarget;
	title: string;
	label?: string | null;
};

/**
 * `[[` opens a picker for existing pages, notes and blocks; `![[` inserts an embed instead.
 * The host renders the list.
 */
export const NoteLinkSuggestion = Extension.create<{ render: () => any }>({
	name: 'noteLinkSuggestion',

	addOptions() {
		return { render: () => ({}) };
	},

	addProseMirrorPlugins() {
		return [
			Suggestion({
				editor: this.editor,
				pluginKey: new PluginKey('noteLinkSuggestion'),
				char: '[[',
				allowSpaces: true,
				allowedPrefixes: null,
				render: this.options.render,
				command: ({ editor, range, props }) => {
					const item = props as NoteLinkSuggestionItem;
					const before = editor.state.doc.textBetween(Math.max(0, range.from - 1), range.from);
					const embed = before === '!';
					const from = before === '!' ? range.from - 1 : range.from;
					// Swallow the closing brackets the writer may have typed already.
					const after = editor.state.doc.textBetween(
						range.to,
						Math.min(editor.state.doc.content.size, range.to + 2)
					);
					const to = range.to + (after === ']]' ? 2 : 0);
					const target = item.target;
					const node = embed
						? { type: 'noteEmbed', attrs: target }
						: {
								type: 'noteLink',
								attrs: { ...target, label: item.label || null, title: item.title }
							};
					editor
						.chain()
						.focus()
						.insertContentAt({ from, to }, embed ? [node] : [node, { type: 'text', text: ' ' }])
						.run();
				}
			})
		];
	}
});
