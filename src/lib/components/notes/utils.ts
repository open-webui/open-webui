import { getAccessToken } from '$lib/stores/session';
import { toast } from 'svelte-sonner';

import { createNewNote } from '$lib/apis/notes';
import { getTimeRange, sanitizeDocument } from '$lib/utils';
import { saveElementPdf } from '$lib/utils/pdf';
import { safeImageUrl } from '$lib/utils/safeImageUrl';
// @ts-expect-error The installed file-saver package has no type declarations.
import fileSaver from 'file-saver';
import type { NoteContent, NotePage, NotePageOperation } from '$lib/apis/notes';
import { noteMarkdownToHtml } from './markdown';

export const downloadNote = async (
	note: { title: string; data: { pages?: NotePage[]; content: NoteContent; files?: any[] } },
	format: string,
	pageId: string | null = null
) => {
	const pages = (
		note.data.pages ?? [
			{
				id: 'main',
				title: note.title,
				inherit_note_title: true,
				content: note.data.content,
				files: note.data.files
			}
		]
	).map((page) =>
		page.id === 'main' && page.inherit_note_title !== false ? { ...page, title: note.title } : page
	);
	const paths = new Map(tabRows(pages).map(({ page, path }) => [page.id, path]));
	const selected = pageId ? pages.filter((page) => page.id === pageId) : pages;
	if (!selected.length) throw new Error('Page no longer exists');
	const title = pageId && pageId !== 'main' ? `${note.title} - ${selected[0].title}` : note.title;
	const md =
		selected.length === 1
			? selected[0].content.md
			: selected.map((page) => `## ${paths.get(page.id)}\n\n${page.content.md}`).join('\n\n');
	if (format !== 'pdf') {
		fileSaver.saveAs(
			new Blob([md], { type: format === 'md' ? 'text/markdown' : 'text/plain' }),
			`${title}.${format}`
		);
		return;
	}
	const html = selected
		.map((page) => {
			const heading = document.createElement('h2');
			heading.textContent = paths.get(page.id) ?? page.title;
			return `<section data-note-page>${selected.length > 1 ? heading.outerHTML : ''}${page.content.html || noteMarkdownToHtml(page.content.md || '')}</section>`;
		})
		.join('');
	await downloadPdf({
		...note,
		title,
		data: {
			...note.data,
			content: { html, md }
		}
	});
};

export const downloadPdf = async (note) => {
	// Define a fixed virtual screen size
	const virtualWidth = 1024; // Fixed width (adjust as needed)
	const virtualHeight = 1400; // Fixed height (adjust as needed)

	// STEP 1. Get a DOM node to render
	const html = sanitizeDocument(note.data?.content?.html ?? '');
	const isDarkMode = document.documentElement.classList.contains('dark');

	let node;
	if (html instanceof HTMLElement) {
		node = html;
	} else {
		const virtualWidth = 800; // px, fixed width for cloned element

		// Clone and style
		node = document.createElement('div');

		// title node
		const titleNode = document.createElement('div');
		titleNode.textContent = note.title;
		titleNode.style.fontSize = '24px';
		titleNode.style.fontWeight = 'medium';
		titleNode.style.paddingBottom = '20px';
		titleNode.style.color = isDarkMode ? 'white' : 'black';
		node.appendChild(titleNode);

		const contentNode = document.createElement('div');

		const template = document.createElement('template');
		template.innerHTML = html;

		const media = 'svg, video, audio, input[type="image" i]';
		for (const element of template.content.querySelectorAll(media)) {
			element.remove();
		}
		for (const element of template.content.querySelectorAll('[srcset], [background], [style]')) {
			element.removeAttribute('srcset');
			element.removeAttribute('background');
			// Escapes can hide an address.
			if (/url\(|image-set\(|\\/i.test(element.getAttribute('style') ?? '')) {
				element.removeAttribute('style');
			}
		}
		for (const img of template.content.querySelectorAll('img[src]')) {
			const src = img.getAttribute('src');
			const file = (note.data?.files ?? []).find((f) => f.id === src.replace('data://', ''));
			img.setAttribute('src', safeImageUrl(file ? file.url : src));
		}
		contentNode.append(template.content);

		node.appendChild(contentNode);

		node.classList.add('text-base-1000');
		node.classList.add('dark:text-base-0');
		node.style.width = `${virtualWidth}px`;
		node.style.position = 'absolute';
		node.style.contain = 'paint';
		node.style.left = '-9999px';
		node.style.height = 'auto';
		node.style.padding = '40px 40px';

		console.log(node);
		document.body.appendChild(node);
	}

	await Promise.all(
		Array.from(node.querySelectorAll('img')).map((img) => img.decode().catch(() => {}))
	);

	try {
		await saveElementPdf(node, `${note.title}.pdf`, {
			width: virtualWidth,
			windowWidth: virtualWidth,
			windowHeight: virtualHeight,
			pageBreakSelector: '[data-note-page]'
		});
	} finally {
		node.remove();
	}
};

// Notes by when they were updated, as [time range, notes] in the list's order.
export const groupNotes = (notes: any[] | null): [string, any[]][] => {
	const groups = new Map<string, any[]>();
	for (const note of notes ?? []) {
		const timeRange = getTimeRange(note.updated_at / 1000000000);
		groups.set(timeRange, [...(groups.get(timeRange) ?? []), note]);
	}
	return [...groups];
};

// Same payload as sidebar page links, so a note can be dropped into split view;
// the text/plain note entry lets the chat composer attach it and a folder take it.
export const setNoteDragData = (
	event: DragEvent,
	note: { id: string; title: string },
	href: string
) => {
	if (!event.dataTransfer) return;
	event.dataTransfer.setData(
		'application/x-open-webui-page',
		JSON.stringify({ type: 'page', href, label: note.title })
	);
	event.dataTransfer.setData('application/x-open-webui-drag', '');
	event.dataTransfer.setData(
		'text/plain',
		JSON.stringify({ type: 'note', id: note.id, title: note.title })
	);
	event.dataTransfer.effectAllowed = 'copyMove';
};

export const createNoteHandler = async (
	title: string,
	md?: string,
	html?: string,
	folderId: string | null = null
) => {
	//  $i18n.t('New Note'),
	const res = await createNewNote(getAccessToken(), {
		// YYYY-MM-DD
		title: title,
		data: {
			content: {
				json: null,
				html: html || noteMarkdownToHtml(md || ''),
				md: md || ''
			}
		},
		meta: null,
		folder_id: folderId,
		access_grants: []
	}).catch((error) => {
		toast.error(`${error}`);
		return null;
	});

	if (res) {
		return res;
	}
};

type Tab = Pick<NotePage, 'id' | 'title' | 'parent_id'>;

export function tabRows<T extends Tab>(pages: T[], collapsed = new Set<string>()) {
	const children = new Map<string | null, T[]>();
	for (const page of pages) {
		const parent = page.parent_id ?? null;
		if (!children.has(parent)) children.set(parent, []);
		children.get(parent)!.push(page);
	}
	const rows: {
		page: T;
		depth: number;
		path: string;
		hasChildren: boolean;
		position: number;
		siblings: number;
	}[] = [];
	const stack = (children.get(null) ?? [])
		.map((page, index, roots) => ({
			page,
			depth: 0,
			path: page.title,
			position: index + 1,
			siblings: roots.length
		}))
		.reverse();
	while (stack.length) {
		const row = stack.pop()!;
		const nested = children.get(row.page.id) ?? [];
		rows.push({ ...row, hasChildren: nested.length > 0 });
		if (!collapsed.has(row.page.id)) {
			stack.push(
				...nested
					.map((page, index) => ({
						page,
						depth: row.depth + 1,
						path: `${row.path} / ${page.title}`,
						position: index + 1,
						siblings: nested.length
					}))
					.reverse()
			);
		}
	}
	return rows;
}

export function tabAncestors(pages: Tab[], id: string) {
	const lookup = new Map(pages.map((page) => [page.id, page]));
	const ancestors: string[] = [];
	let parent = lookup.get(id)?.parent_id;
	while (parent && !ancestors.includes(parent)) {
		ancestors.unshift(parent);
		parent = lookup.get(parent)?.parent_id;
	}
	return ancestors;
}

export function tabBranchIds(pages: Tab[], id: string) {
	const children = new Map<string, string[]>();
	for (const page of pages) {
		if (page.parent_id) {
			if (!children.has(page.parent_id)) children.set(page.parent_id, []);
			children.get(page.parent_id)!.push(page.id);
		}
	}
	const ids = new Set<string>();
	const stack = [id];
	while (stack.length) {
		const next = stack.pop()!;
		if (ids.has(next)) continue;
		ids.add(next);
		stack.push(...(children.get(next) ?? []));
	}
	return ids;
}

export function siblingMove(
	pages: Tab[],
	id: string,
	direction: number
): Omit<NotePageOperation, 'revision'> | null {
	const page = pages.find((page) => page.id === id);
	if (!page || page.id === 'main') return null;
	const parent_id = page.parent_id ?? null;
	const siblings = pages.filter(
		(page) => page.id !== 'main' && (page.parent_id ?? null) === parent_id
	);
	const index = siblings.findIndex((page) => page.id === id);
	const next = index + direction;
	if (next < 0 || next >= siblings.length) return null;
	return {
		action: 'move',
		page_id: id,
		parent_id,
		before_id: siblings[direction < 0 ? next : next + 1]?.id ?? null
	};
}

export type PageDropPosition = 'before' | 'inside' | 'after';

export function pageDropMove(
	pages: Tab[],
	id: string,
	targetId: string,
	position: PageDropPosition
): Omit<NotePageOperation, 'revision'> | null {
	const target = pages.find((page) => page.id === targetId);
	if (
		id === 'main' ||
		!pages.some((page) => page.id === id) ||
		!target ||
		tabBranchIds(pages, id).has(targetId) ||
		(targetId === 'main' && position === 'before')
	)
		return null;
	const parent_id = position === 'inside' ? targetId : (target.parent_id ?? null);
	const siblings = pages.filter((page) => (page.parent_id ?? null) === parent_id && page.id !== id);
	return {
		action: 'move',
		page_id: id,
		parent_id,
		before_id:
			position === 'before'
				? targetId
				: position === 'after'
					? (siblings[siblings.findIndex((page) => page.id === targetId) + 1]?.id ?? null)
					: null
	};
}

export function contentFiles(content: NoteContent | undefined) {
	const files = new Map<string, { id: string; type: string; name: string; size: number }>();
	const stack = content?.json ? [content.json] : [];
	while (stack.length) {
		const node = stack.pop();
		if (node?.type === 'fileAttachment' && node.attrs?.id) {
			files.set(node.attrs.id, { ...node.attrs, type: 'file' });
		}
		stack.push(...(node?.content ?? []).slice().reverse());
	}
	return [...files.values()];
}
