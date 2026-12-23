import { Node } from '@tiptap/core';
import { DOMSerializer, Node as PMNode } from '@tiptap/pm/model';

import {
	findBlock,
	noteHref,
	parseNoteHref,
	savedTitle,
	type NoteDirectory,
	type NoteTarget
} from '$lib/components/notes/links';
import { noteMarkdownToHtml } from '$lib/components/notes/markdown';
import { sanitizeDocument } from '$lib/utils';

/** The JSON an embed shows: a whole page, a block, or a heading with its section. */
const embeddedContent = (json: any, blockId?: string | null) => {
	if (!json || !blockId) return json?.content ?? [];
	const siblings = (parent: any): any[] | null => {
		const index = (parent.content ?? []).findIndex((node: any) => node.attrs?.id === blockId);
		if (index === -1) {
			for (const child of parent.content ?? []) {
				const found = siblings(child);
				if (found) return found;
			}
			return null;
		}
		const block = parent.content[index];
		if (block.type !== 'heading') return [block];
		// Obsidian's rule: a heading embeds everything up to the next heading of its level or higher.
		const end = parent.content.findIndex(
			(node: any, i: number) =>
				i > index && node.type === 'heading' && node.attrs.level <= block.attrs.level
		);
		return parent.content.slice(index, end === -1 ? undefined : end);
	};
	return siblings(json) ?? (findBlock(json, blockId) ? [findBlock(json, blockId)] : []);
};

/**
 * A page, heading section or block of a note shown read-only inside another page (![[...]]).
 * Embeds inside an embed render as links, so embeds can never recurse.
 */
export default Node.create<{
	directory: NoteDirectory | null;
	currentNoteId: () => string;
}>({
	name: 'noteEmbed',
	group: 'block',
	atom: true,
	draggable: true,

	addOptions() {
		return { directory: null, currentNoteId: () => '' };
	},

	addAttributes() {
		return {
			noteId: { default: null },
			pageId: { default: null },
			blockId: { default: null },
			title: { default: null }
		};
	},

	parseHTML() {
		return [
			{
				tag: 'div[data-type="note-embed"]',
				getAttrs: (element) => {
					const target = parseNoteHref(element.getAttribute('data-href'));
					return target ? { ...target, title: target.blockId ? null : element.textContent } : false;
				}
			}
		];
	},

	renderHTML({ node }) {
		const href = noteHref(node.attrs as NoteTarget);
		const title =
			savedTitle(this.options.directory, node.attrs as NoteTarget, this.options.currentNoteId()) ||
			href;
		return [
			'div',
			{ 'data-type': 'note-embed', 'data-href': href },
			['a', { href }, String(title)]
		];
	},

	addNodeView() {
		return ({ node, editor }) => {
			const dom = document.createElement('div');
			dom.className = 'note-embed';
			dom.contentEditable = 'false';
			const header = document.createElement('a');
			header.className = 'note-embed-title';
			const body = document.createElement('div');
			body.className = 'note-embed-body';
			dom.append(header, body);
			let attrs = node.attrs as NoteTarget;

			const render = () => {
				const directory = this.options.directory;
				const title = directory?.title(attrs, this.options.currentNoteId());
				header.href = noteHref(attrs);
				header.textContent = title || attrs.title || attrs.noteId;
				dom.classList.toggle('unresolved', title === null);
				const note = directory?.get(attrs.noteId);
				const page = note
					? attrs.pageId
						? note.data.pages.find((p) => p.id === attrs.pageId)
						: note.data.pages[0]
					: null;
				body.replaceChildren();
				if (!page) return;
				if (!page.content?.json) {
					// Pages written as Markdown by other writers have no editor JSON yet.
					if (!attrs.blockId)
						body.innerHTML = sanitizeDocument(
							page.content?.html || noteMarkdownToHtml(page.content?.md ?? '')
						);
					return;
				}
				try {
					const content = embeddedContent(page.content.json, attrs.blockId).map((json: any) =>
						PMNode.fromJSON(editor.schema, json)
					);
					const serializer = DOMSerializer.fromSchema(editor.schema);
					for (const child of content) body.append(serializer.serializeNode(child));
					for (const link of body.querySelectorAll(
						'a[data-type="note-link"]:not([data-label]), [data-type="note-embed"] a'
					)) {
						const target = parseNoteHref(link.getAttribute('href'));
						const current = target && directory?.title(target, this.options.currentNoteId());
						if (current) link.textContent = current;
					}
					for (const element of body.querySelectorAll('a, code')) element.removeAttribute('class');
				} catch {
					body.textContent = '';
				}
			};
			const unsubscribe = this.options.directory?.version.subscribe(render);
			render();

			// NoteLink's handleClick opens these links; this only stops the browser following them.
			dom.addEventListener('click', (event) => {
				if ((event.target as HTMLElement).closest('a')) event.preventDefault();
			});

			return {
				dom,
				update: (updated) => {
					if (updated.type.name !== 'noteEmbed') return false;
					attrs = updated.attrs as NoteTarget;
					render();
					return true;
				},
				ignoreMutation: () => true,
				destroy: () => unsubscribe?.()
			};
		};
	}
});
