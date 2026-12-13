import { Extension } from '@tiptap/core';
import { Plugin, PluginKey } from '@tiptap/pm/state';
import { ySyncPluginKey } from 'y-prosemirror';
import { v4 as uuidv4 } from 'uuid';

// Blocks a note link or embed can point at; their ids survive edits, so links do too.
export const BLOCK_ID_TYPES = [
	'paragraph',
	'heading',
	'blockquote',
	'codeBlock',
	'listItem',
	'taskItem',
	'table',
	'callout',
	'mathBlock',
	'footnoteDefinition'
];

/** Gives every linkable block a unique `id` (data-id in HTML), as Tiptap's UniqueID does. */
export default Extension.create({
	name: 'blockId',

	addGlobalAttributes() {
		return [
			{
				types: BLOCK_ID_TYPES,
				attributes: {
					id: {
						default: null,
						keepOnSplit: false,
						parseHTML: (element) => element.getAttribute('data-id'),
						renderHTML: (attributes) => (attributes.id ? { 'data-id': attributes.id } : {})
					}
				}
			}
		];
	},

	addProseMirrorPlugins() {
		return [
			new Plugin({
				key: new PluginKey('blockId'),
				appendTransaction: (transactions, _oldState, newState) => {
					// Remote steps come with their ids; the client that made the block assigns one.
					if (
						!transactions.some((tr) => tr.docChanged && !tr.getMeta(ySyncPluginKey)?.isChangeOrigin)
					)
						return null;
					const seen = new Set<string>();
					const tr = newState.tr;
					newState.doc.descendants((node, pos) => {
						if (!BLOCK_ID_TYPES.includes(node.type.name)) return;
						if (node.attrs.id && !seen.has(node.attrs.id)) {
							seen.add(node.attrs.id);
							return;
						}
						const id = uuidv4();
						seen.add(id);
						tr.setNodeAttribute(pos, 'id', id);
					});
					if (!tr.docChanged) return null;
					return tr.setMeta('addToHistory', false);
				}
			})
		];
	}
});
