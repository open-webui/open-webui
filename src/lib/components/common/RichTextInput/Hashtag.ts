import { Extension } from '@tiptap/core';
import { Plugin, PluginKey } from '@tiptap/pm/state';
import { Decoration, DecorationSet } from '@tiptap/pm/view';
import type { Node as PMNode } from '@tiptap/pm/model';
import Suggestion from '@tiptap/suggestion';

// Obsidian's tag rule, matching the server's: letters, digits, _, - and / for nesting, not all digits.
const TAG = /(?<![\p{L}\p{N}_#&/])#([\p{L}\p{N}_/-]*[\p{L}_/-][\p{L}\p{N}_/-]*)/gu;

const decorate = (doc: PMNode) => {
	const decorations: Decoration[] = [];
	doc.descendants((node, pos) => {
		if (node.type.spec.code) return false;
		if (!node.isText || node.marks.some((mark) => ['code', 'link'].includes(mark.type.name)))
			return;
		for (const match of node.text!.matchAll(TAG)) {
			const from = pos + match.index!;
			const name = match[1].replace(/\/+$/, '');
			decorations.push(
				Decoration.inline(from, from + name.length + 1, { class: 'note-tag', 'data-tag': name })
			);
		}
	});
	return DecorationSet.create(doc, decorations);
};

/**
 * Obsidian's inline #tags: plain text the server reads into the note's tags, shown as
 * tags here. Clicking one opens the notes carrying it; typing `#` suggests existing tags.
 */
export default Extension.create<{ onOpen: (tag: string) => void; render: () => any }>({
	name: 'hashtag',

	addOptions() {
		return { onOpen: () => {}, render: () => ({}) };
	},

	addProseMirrorPlugins() {
		const key = new PluginKey<DecorationSet>('hashtag');
		return [
			new Plugin({
				key,
				state: {
					init: (_, state) => decorate(state.doc),
					apply: (tr, decorations) => (tr.docChanged ? decorate(tr.doc) : decorations)
				},
				props: {
					decorations: (state) => key.getState(state),
					handleClick: (_view, _pos, event) => {
						const tag = (event.target as HTMLElement).closest?.('.note-tag');
						if (!tag) return false;
						this.options.onOpen(tag.getAttribute('data-tag')!);
						return true;
					}
				}
			}),
			Suggestion({
				editor: this.editor,
				pluginKey: new PluginKey('hashtagSuggestion'),
				char: '#',
				render: this.options.render,
				command: ({ editor, range, props }) => {
					editor.chain().focus().insertContentAt(range, `#${props.name} `).run();
				}
			})
		];
	}
});
