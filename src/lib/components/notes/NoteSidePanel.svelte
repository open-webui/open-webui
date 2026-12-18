<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import type { Editor } from '@tiptap/core';

	import { getNoteBacklinks, type NoteBacklink } from '$lib/apis/notes';
	import type { NoteDirectory, NoteTarget } from './links';

	const i18n: any = getContext('i18n');

	export let editor: Editor | null;
	export let noteId: string;
	export let pageId: string;
	export let directory: NoteDirectory;
	export let onOpen: (target: NoteTarget, event?: MouseEvent) => void;
	export let view: 'outline' | 'links';

	const { version } = directory;

	type Heading = { id: string | null; level: number; text: string; pos: number; size: number };
	let headings: Heading[] = [];
	let outgoing: { target: NoteTarget; embed: boolean }[] = [];
	$: if (editor) read(editor);
	function read(editor: Editor) {
		const doc = editor.state.doc;
		headings = [];
		outgoing = [];
		doc.descendants((node, pos, parent) => {
			if (node.type.name === 'heading')
				headings.push({
					id: node.attrs.id,
					level: node.attrs.level,
					text: node.textContent,
					pos,
					size: node.nodeSize
				});
			if (node.type.name === 'noteLink' || node.type.name === 'noteEmbed')
				outgoing.push({ target: node.attrs as NoteTarget, embed: node.type.name === 'noteEmbed' });
			return parent === doc || node.type.name !== 'heading';
		});
	}

	function reveal(heading: Heading) {
		if (!editor) return;
		const element = editor.view.nodeDOM(heading.pos) as HTMLElement | null;
		element?.scrollIntoView({ block: 'start', behavior: 'smooth' });
		editor.commands.setTextSelection(heading.pos + 1);
	}

	/** A top-level heading's section: it and everything up to the next heading of its level or higher. */
	function section(index: number) {
		const doc = editor!.state.doc;
		const heading = headings[index];
		const end = headings.find((h, i) => i > index && h.level <= heading.level);
		return { from: heading.pos, to: end ? end.pos : doc.content.size };
	}

	// Dragging a heading moves its whole section, as Obsidian's outline does.
	let draggedIndex: number | null = null;
	function dropOn(index: number) {
		if (!editor || draggedIndex === null || draggedIndex === index) return;
		const doc = editor.state.doc;
		const isTop = (h: Heading) => doc.resolve(h.pos).depth === 0;
		if (!isTop(headings[draggedIndex]) || !isTop(headings[index])) return;
		const { from, to } = section(draggedIndex);
		const target = headings[index].pos;
		if (target >= from && target < to) return;
		const slice = doc.slice(from, to);
		const tr = editor.state.tr.delete(from, to);
		tr.insert(tr.mapping.map(target), slice.content);
		editor.view.dispatch(tr);
		draggedIndex = null;
	}

	let backlinks: NoteBacklink[] = [];
	let loadedFor = '';
	$: if (view === 'links' && `${noteId}:${pageId}` !== loadedFor) loadLinks();
	async function loadLinks() {
		loadedFor = `${noteId}:${pageId}`;
		backlinks = await getNoteBacklinks(getAccessToken(), noteId, pageId).catch(() => []);
	}

	// Takes the directory version so titles re-render when a target loads or is renamed.
	const label = (target: NoteTarget, _version: number) => directory.title(target, noteId);

	const rowClass =
		'flex w-full min-w-0 items-start gap-2 rounded-lg px-2 py-1 text-start text-[0.8125rem] text-base-700 transition hover:text-base-1000 dark:text-base-300 dark:hover:text-base-0';
</script>

<div class="flex h-full min-h-0 flex-col">
	<div class="min-h-0 flex-1 overflow-y-auto px-1 pb-4">
		{#if view === 'outline'}
			{#if headings.length}
				<ul aria-label={$i18n.t('Outline')}>
					{#each headings as heading, index (heading.pos)}
						<li
							draggable={editor?.isEditable}
							on:dragstart={() => (draggedIndex = index)}
							on:dragover|preventDefault
							on:drop|preventDefault={() => dropOn(index)}
						>
							<button
								class={rowClass}
								style="padding-inline-start: {0.5 + (heading.level - 1) * 0.75}rem"
								on:click={() => reveal(heading)}
							>
								<span class="truncate">{heading.text || $i18n.t('Untitled')}</span>
							</button>
						</li>
					{/each}
				</ul>
			{:else}
				<p class="px-2 py-1 text-xs text-base-500">{$i18n.t('No headings')}</p>
			{/if}
		{:else}
			<section class="mb-3">
				<h3 class="px-2 pt-1 pb-0.5 text-[0.6875rem] text-base-500">{$i18n.t('Backlinks')}</h3>
				{#each backlinks as link}
					<button
						class={rowClass}
						on:click={(event) =>
							onOpen({ noteId: link.note_id, pageId: link.page_id, blockId: link.block_id }, event)}
					>
						<div class="min-w-0 flex-1">
							<div class="truncate">
								{link.note_title}{link.page_title && link.page_title !== link.note_title
									? ` › ${link.page_title}`
									: ''}
							</div>
							{#if link.context}
								<div class="line-clamp-2 text-xs text-base-500">{link.context}</div>
							{/if}
						</div>
						{#if link.kind === 'embed'}
							<span class="shrink-0 text-[0.625rem] text-base-500">{$i18n.t('Embed')}</span>
						{/if}
					</button>
				{:else}
					<p class="px-2 py-1 text-xs text-base-500">{$i18n.t('No backlinks')}</p>
				{/each}
			</section>

			<section>
				<h3 class="px-2 pt-1 pb-0.5 text-[0.6875rem] text-base-500">{$i18n.t('Outgoing links')}</h3>
				{#each outgoing as link}
					{@const title = label(link.target, $version)}
					<button class={rowClass} on:click={(event) => onOpen(link.target, event)}>
						<span
							class="min-w-0 flex-1 truncate {title === null ? 'text-base-500 line-through' : ''}"
							>{title ?? link.target.noteId}</span
						>
						{#if link.embed}
							<span class="shrink-0 text-[0.625rem] text-base-500">{$i18n.t('Embed')}</span>
						{/if}
					</button>
				{:else}
					<p class="px-2 py-1 text-xs text-base-500">{$i18n.t('No outgoing links')}</p>
				{/each}
			</section>
		{/if}
	</div>
</div>
