<script lang="ts">
	import { getContext, onDestroy, onMount } from 'svelte';

	import PreviewMarkdown from '$lib/components/layout/Search/PreviewMarkdown.svelte';
	import { blockText, findBlock, pageTitle, type NoteDirectory, type NoteTarget } from './links';

	const i18n: any = getContext('i18n');

	export let directory: NoteDirectory;
	export let target: NoteTarget;
	export let anchor: HTMLElement;
	export let onClose: () => void;

	const { version } = directory;
	let panel: HTMLDivElement;

	let note: ReturnType<NoteDirectory['get']>;
	$: {
		$version;
		note = directory.get(target.noteId);
	}
	$: page = note
		? target.pageId
			? note.data.pages.find((p) => p.id === target.pageId)
			: note.data.pages[0]
		: null;
	$: block = page && target.blockId ? findBlock(page.content?.json, target.blockId) : null;
	$: content =
		note && page
			? `## ${pageTitle(note, page)}\n\n${block ? blockText(block) : (page.content?.md ?? '')}`
			: '';

	const rect = anchor.getBoundingClientRect();
	const style = `top: ${Math.round(rect.bottom + 6)}px; left: ${Math.round(rect.left)}px;`;

	// The preview stays while the pointer is on the link or on the preview, as in Obsidian.
	const leave = (event: MouseEvent) => {
		const next = event.relatedTarget as Node | null;
		if (!next || (!panel?.contains(next) && !anchor.contains(next))) onClose();
	};
	const key = (event: KeyboardEvent) => event.key === 'Escape' && onClose();
	onMount(() => {
		anchor.addEventListener('mouseleave', leave);
		document.addEventListener('keydown', key);
	});
	onDestroy(() => {
		anchor.removeEventListener('mouseleave', leave);
		document.removeEventListener('keydown', key);
	});
</script>

<div
	bind:this={panel}
	role="tooltip"
	on:mouseleave={leave}
	class="fixed z-50 max-h-80 w-[min(26rem,calc(100vw-2rem))] overflow-y-auto rounded-2xl border border-base-100 bg-base-0 px-4 py-3 text-sm shadow-lg dark:border-base-800 dark:bg-base-850"
	{style}
>
	{#if note === null || (note && !page)}
		<p class="text-xs text-base-500">{$i18n.t('This page no longer exists')}</p>
	{:else if content}
		<PreviewMarkdown id={`note-link-preview-${target.noteId}-${target.pageId ?? ''}`} {content} />
	{/if}
</div>
