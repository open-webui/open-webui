<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { goto } from '$app/navigation';
	import { toast } from 'svelte-sonner';
	import type { AppLayoutContext } from '$lib/types';
	import dayjs from '$lib/dayjs';
	import { canUseCanvas, canUseNotes, user } from '$lib/stores';
	import { refreshPins } from '$lib/stores/pins';
	import { closePageTabs } from '$lib/stores/chatViewStates';
	import { deleteNoteById } from '$lib/apis/notes';
	import { createCanvas, deleteCanvasById } from '$lib/apis/canvases';
	import { deleteArtifactById } from '$lib/apis/artifacts';
	import type { FolderLibraryItem } from '$lib/apis/folders';
	import { createNoteHandler, groupNotes } from '$lib/components/notes/utils';
	import { withListFocus } from '$lib/utils/listFocus';
	import NoteItem from '$lib/components/notes/Notes/NoteItem.svelte';
	import DeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Loader from '$lib/components/common/Loader.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import LibraryItem from './FolderLibraryItem.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

	/** The folder's notes, canvases and artifacts as one list; each opens as its own page, in a tab beside the folder. */
	export let folderId: string;
	export let items: FolderLibraryItem[] = [];
	export let total = 0;
	export let loading = false;
	export let canCreate = false;
	// The server already searched by this; it only changes the empty state.
	export let query = '';
	export let onReload: () => Promise<void>;
	export let onMore: () => Promise<void>;

	let deleting: FolderLibraryItem | null = null;
	let showDelete = false;
	let listElement: HTMLDivElement;

	const hrefOf = (item: FolderLibraryItem) =>
		`/${{ note: 'notes', canvas: 'canvases', artifact: 'artifacts' }[item.type]}/${item.id}`;
	const deleteItem = {
		note: deleteNoteById,
		canvas: deleteCanvasById,
		artifact: deleteArtifactById
	};
	const deleteFor = (item: FolderLibraryItem) =>
		item.user_id === $user?.id || $user?.role === 'admin'
			? () => {
					deleting = item;
					showDelete = true;
				}
			: null;

	function open(href: string, label = '') {
		if (appLayout?.openPageTab) appLayout.openPageTab({ href, label });
		else void goto(href);
	}

	export async function startNewNote() {
		const note = await createNoteHandler(
			dayjs().locale($i18n.language).format('YYYY-MM-DD'),
			'',
			'',
			folderId
		);
		if (!note) return;
		open(`/notes/${note.id}`, note.title);
		await onReload();
	}

	export async function startNewCanvas() {
		const canvas = await createCanvas(
			getAccessToken(),
			$i18n.t('Untitled canvas'),
			folderId
		).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (!canvas) return;
		open(`/canvases/${canvas.id}`, canvas.title);
		await onReload();
	}

	async function remove(item: FolderLibraryItem) {
		const res = await deleteItem[item.type](getAccessToken(), item.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (!res) return;
		closePageTabs(hrefOf(item));
		await refreshPins(getAccessToken());
		await onReload();
	}
</script>

<DeleteConfirmDialog
	bind:show={showDelete}
	title={deleting?.type === 'canvas'
		? $i18n.t('Delete canvas?')
		: deleting?.type === 'artifact'
			? $i18n.t('Delete artifact?')
			: $i18n.t('Delete note?')}
	on:confirm={() => deleting && withListFocus(listElement, deleting, remove)}
>
	<div class="truncate text-sm text-base-500">
		{$i18n.t('This will delete')} <span class="font-normal">{deleting?.title}</span>.
	</div>
</DeleteConfirmDialog>

<div class="sr-only" aria-live="polite" aria-atomic="true">
	{#if query.trim()}
		{total === 0
			? $i18n.t('No results found')
			: total === 1
				? $i18n.t('1 item')
				: $i18n.t('{{count}} items', { count: total })}
	{/if}
</div>

{#if loading && !items.length}
	<div class="flex h-full items-center justify-center"><Spinner className="size-4" /></div>
{:else if query.trim() && !items.length}
	<div
		class="flex h-full items-center justify-center px-6 pb-16 text-sm text-base-500 dark:text-base-400"
	>
		{$i18n.t('No results found')}
	</div>
{:else if !items.length}
	<div class="flex h-full flex-col items-center justify-center gap-1 px-6 pb-16 text-center">
		<div class="text-sm text-base-800 dark:text-base-100">{$i18n.t('Nothing here yet')}</div>
		<div class="text-xs text-base-500 dark:text-base-400">
			{$i18n.t('Notes, canvases and artifacts in this folder will show up here.')}
		</div>
		{#if canCreate}
			<div
				class="mt-2 flex items-center gap-3 text-xs text-base-400 dark:text-base-500 [&>button]:transition-colors [&>button:hover]:text-base-600 dark:[&>button:hover]:text-base-300"
			>
				{#if $canUseNotes}
					<button type="button" on:click={startNewNote}>{$i18n.t('New Note')}</button>
				{/if}
				{#if $canUseCanvas}
					<button type="button" on:click={startNewCanvas}>{$i18n.t('New canvas')}</button>
				{/if}
			</div>
		{/if}
	</div>
{:else}
	{@const groups = groupNotes(items)}
	<div
		bind:this={listElement}
		class="scrollbar-hidden h-full overflow-y-auto px-3 pt-1.5 pb-6 @container"
	>
		{#each groups as [timeRange, group], idx (timeRange)}
			<div class="w-full px-2 pb-1 text-xs text-base-500 dark:text-base-500">
				{$i18n.t(timeRange)}
			</div>
			<ul
				class="{groups.length - 1 !== idx ? 'mb-3' : ''} flex flex-col gap-y-0.5"
				aria-label={$i18n.t(timeRange)}
			>
				{#each group as item (item.id)}
					{#if item.type === 'note'}
						<NoteItem
							note={item}
							href={hrefOf(item)}
							editable={item.write_access}
							showIcon
							onOpen={(href) => open(href, item.title)}
							onChange={() => withListFocus(listElement, item, onReload)}
							onDelete={deleteFor(item)}
						/>
					{:else}
						<LibraryItem
							{item}
							href={hrefOf(item)}
							onOpen={(href) => open(href, item.title)}
							onChange={() => withListFocus(listElement, item, onReload)}
							onDelete={deleteFor(item)}
						/>
					{/if}
				{/each}
			</ul>
		{/each}
		{#if items.length < total}
			<Loader on:visible={onMore}>
				<div class="flex h-10 items-center justify-center"><Spinner className="size-3.5" /></div>
			</Loader>
		{/if}
	</div>
{/if}
