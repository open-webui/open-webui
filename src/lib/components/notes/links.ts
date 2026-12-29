import { getAccessToken } from '$lib/stores/session';
import { writable } from 'svelte/store';

import { getNoteById, type NotePage } from '$lib/apis/notes';
import { decodeString } from '$lib/utils';

/** A link target: a note, one of its pages, or one block in a page. */
export type NoteTarget = {
	noteId: string;
	pageId?: string | null;
	blockId?: string | null;
	title?: string | null;
};

type DirectoryNote = { id: string; title: string; data: { pages: NotePage[] } };

export const noteHref = ({ noteId, pageId, blockId }: NoteTarget) =>
	`/notes/${encodeURIComponent(noteId)}${pageId ? `?page=${encodeURIComponent(pageId)}` : ''}${
		blockId ? `#${encodeURIComponent(blockId)}` : ''
	}`;

/** The target of a note URL, relative or on this site; null for any other link. */
export const parseNoteHref = (href: string | null | undefined): NoteTarget | null => {
	if (!href) return null;
	let url: URL;
	try {
		url = new URL(href, window.location.origin);
	} catch {
		return null;
	}
	const match = url.pathname.match(/^\/notes\/([\w-]+)$/);
	if (url.origin !== window.location.origin || !match || match[1] === 'new') return null;
	return {
		noteId: match[1],
		pageId: url.searchParams.get('page'),
		blockId: url.hash ? decodeString(url.hash.slice(1)) : null
	};
};

export const pageTitle = (note: DirectoryNote, page: NotePage) =>
	page.id === note.data.pages[0]?.id && page.inherit_note_title !== false
		? note.title || 'Untitled'
		: page.title;

/** Walks editor JSON for the block with this id. */
export const findBlock = (json: any, blockId: string): any => {
	const stack = [json];
	while (stack.length) {
		const node = stack.pop();
		if (!node || typeof node !== 'object') continue;
		if (node.attrs?.id === blockId && node.type !== 'fileAttachment' && node.type !== 'mention')
			return node;
		stack.push(...(node.content ?? []));
	}
	return null;
};

export const blockText = (node: any): string =>
	node?.text ?? (node?.content ?? []).map(blockText).join(node?.type === 'doc' ? '\n' : '');

/** Headings and other linkable blocks of a page, for picking a block to link to. */
export const pageBlocks = (json: any) => {
	const blocks: { id: string; type: string; level?: number; text: string }[] = [];
	const stack = [json];
	while (stack.length) {
		const node = stack.shift();
		if (!node || typeof node !== 'object') continue;
		if (node.attrs?.id && node.type !== 'fileAttachment' && node.type !== 'mention') {
			const text = blockText(node).trim();
			if (text) blocks.push({ id: node.attrs.id, type: node.type, level: node.attrs.level, text });
			if (node.type !== 'table') continue;
		}
		stack.unshift(...(node.content ?? []));
	}
	return blocks;
};

/**
 * Notes that links point at, loaded once and kept current, so a link always shows the
 * target's present title. The open note is set from the editor, so its renames show at once.
 */
export const createNoteDirectory = () => {
	const notes = new Map<string, DirectoryNote | null>();
	const loading = new Map<string, Promise<void>>();
	const version = writable(0);
	const bump = () => version.update((value) => value + 1);

	const load = (noteId: string) => {
		if (notes.has(noteId) || loading.has(noteId)) return loading.get(noteId);
		const promise = getNoteById(getAccessToken(), noteId)
			.then((note) => {
				notes.set(noteId, note ?? null);
			})
			.catch(() => {
				notes.set(noteId, null);
			})
			.finally(() => {
				loading.delete(noteId);
				bump();
			});
		loading.set(noteId, promise);
		return promise;
	};

	/** The note, if loaded; undefined while loading, null when missing or not readable. */
	const get = (noteId: string) => {
		if (!notes.has(noteId)) load(noteId);
		return notes.get(noteId);
	};

	/** Display title, or null when the target is gone; undefined while it loads. */
	const title = (target: NoteTarget, currentNoteId?: string): string | null | undefined => {
		const note = get(target.noteId);
		if (!note) return note;
		const page = target.pageId
			? note.data.pages.find((p) => p.id === target.pageId)
			: note.data.pages[0];
		if (!page) return null;
		const parts =
			target.noteId === currentNoteId && target.pageId
				? [pageTitle(note, page)]
				: [
						note.title || 'Untitled',
						...(target.pageId && page !== note.data.pages[0] ? [page.title] : [])
					];
		if (target.blockId) {
			const block = findBlock(page.content?.json, target.blockId);
			if (!block) return null;
			parts.push(blockText(block).trim());
		}
		return parts.join(' › ');
	};

	return {
		version,
		get,
		load,
		title,
		set: (note: DirectoryNote) => {
			notes.set(note.id, note);
			bump();
		},
		/** Drop a note so the next read reloads it, e.g. after it changed elsewhere. */
		forget: (noteId: string) => {
			if (notes.delete(noteId)) bump();
		}
	};
};

export type NoteDirectory = ReturnType<typeof createNoteDirectory>;

/** The name to save with a link. Every reader gets it, so only the note's own pages use their current title. */
export const savedTitle = (
	directory: NoteDirectory | null,
	target: NoteTarget,
	currentNoteId: string
): string | null => {
	const ownTitle = target.noteId === currentNoteId ? directory?.title(target, currentNoteId) : null;
	// The title of a paragraph is its whole text.
	return ownTitle || (target.blockId ? null : target.title) || null;
};
