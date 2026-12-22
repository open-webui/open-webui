<script lang="ts">
	import { getContext } from 'svelte';

	import { folders, user } from '$lib/stores';
	import type { FolderDetails } from '$lib/stores/folderStates';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import FolderIcon from '$lib/components/icons/Folder.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import MoveIcon from '$lib/components/layout/Sidebar/icons/Move.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	/** The Move submenu of a note, canvas or artifact's menu. The menu closes itself in onMove. */
	export let folderId: string | null = null;
	export let onMove: (folderId: string | null) => void;
	export let excludeIds: string[] = [];

	$: options = ($folders as FolderDetails[])
		.filter((folder) => folder.user_id === $user?.id && !excludeIds.includes(folder.id))
		.sort((a, b) => b.updated_at - a.updated_at);

	const row =
		'select-none flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 overflow-hidden rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100';
</script>

{#if folderId || options.length > 0}
	<DropdownSub contentClass="select-none z-50 max-h-52 overflow-y-auto scrollbar-hidden">
		<button slot="trigger" type="button" class={row}>
			<MoveIcon className="size-3.5" />
			<div class="flex items-center">{$i18n.t('Move')}</div>
		</button>

		{#if folderId}
			<button type="button" class={row} on:click={() => onMove(null)}>
				<div class="flex items-center">{$i18n.t('No folder')}</div>
			</button>
		{/if}
		{#each options as folder (folder.id)}
			<button
				role="menuitemradio"
				aria-checked={folder.id === folderId}
				type="button"
				class={row}
				disabled={folder.id === folderId}
				on:click={() => onMove(folder.id)}
			>
				<div class="shrink-0"><FolderIcon className="size-3.5" /></div>
				<div class="min-w-0 flex-1 truncate text-start">{folder?.name ?? 'Folder'}</div>
				{#if folder.id === folderId}<Check className="size-3! shrink-0" />{/if}
			</button>
		{/each}
	</DropdownSub>
{/if}
