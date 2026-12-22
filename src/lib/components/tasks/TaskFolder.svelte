<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { getFolders } from '$lib/apis/folders';
	import type { FolderDetails } from '$lib/stores/folderStates';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Emoji from '$lib/components/common/Emoji.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import FolderIcon from '$lib/components/icons/Folder.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	type FolderOption = { id: string; name: string; icon?: string | null };

	export let folder: FolderOption | null;
	export let disabled = false;
	export let show = false;
	export let onChange: (folder: FolderOption) => void;

	let query = '';
	let options: FolderOption[] | null = null;

	// The folders the user can add tasks to: their own, and shared ones they can edit.
	const load = async () => {
		const folders = await getFolders(getAccessToken()).catch(() => []);
		options = ((folders ?? []) as FolderDetails[])
			.filter((item) => item.write_access)
			.map((item) => ({ id: item.id, name: item.name, icon: item.meta?.icon ?? null }))
			.sort((a, b) => a.name.localeCompare(b.name));
	};
	$: if (show && !options) void load();

	$: needle = query.trim().toLowerCase();
	$: matches = (options ?? []).filter(
		(item) => !needle || item.name.toLowerCase().includes(needle)
	);

	const pick = (item: FolderOption) => {
		show = false;
		query = '';
		if (item.id !== folder?.id) onChange(item);
	};
</script>

{#snippet icon(item: FolderOption | null)}
	{#if item?.icon}
		<Emoji shortCode={item.icon} className="size-3.5 shrink-0" />
	{:else}
		<FolderIcon className="size-3.5 shrink-0" strokeWidth="1.75" />
	{/if}
{/snippet}

{#if disabled}
	<span class="flex min-w-0 items-center gap-1.5 text-xs">
		{@render icon(folder)}<span class="truncate">{folder?.name ?? ''}</span>
	</span>
{:else}
	<Dropdown
		role="dialog"
		ariaLabel={$i18n.t('Folder')}
		bind:show
		align="start"
		onOpenChange={() => (query = '')}
	>
		<button
			type="button"
			class="flex h-6 min-w-0 shrink-0 items-center gap-1.5 rounded-md px-1 text-xs transition-colors hover:text-base-900 dark:hover:text-base-0 {folder
				? ''
				: 'text-base-400 dark:text-base-500'}"
			aria-label={folder ? `${$i18n.t('Folder')}: ${folder.name}` : $i18n.t('Choose a folder')}
		>
			{@render icon(folder)}
			<span class="truncate">{folder?.name ?? $i18n.t('Choose a folder')}</span>
		</button>
		<DropdownMenu slot="content" className="w-56 max-h-72 overflow-y-auto">
			<div class="flex h-[1.6875rem] items-center gap-2 px-2">
				<div class="sr-only" aria-live="polite" aria-atomic="true">
					{#if query && options}
						{matches.length === 0
							? $i18n.t('No folders found')
							: matches.length === 1
								? $i18n.t('1 item')
								: $i18n.t('{{count}} items', { count: matches.length })}
					{/if}
				</div>
				<input
					class="min-w-0 flex-1 bg-transparent text-[0.8125rem] outline-none placeholder:text-base-400 dark:placeholder:text-base-500"
					aria-label={$i18n.t('Search Folders')}
					placeholder={$i18n.t('Search Folders')}
					bind:value={query}
					on:keydown={(event) => {
						if (event.key === 'Enter' && matches[0]) {
							event.preventDefault();
							pick(matches[0]);
						}
					}}
				/>
			</div>
			<hr class="border-base-50/30 dark:border-base-800/30" />
			<div role={matches.length ? 'menu' : undefined} class="dropdown-items">
				{#each matches as item (item.id)}
					<button
						type="button"
						role="menuitemradio"
						aria-checked={folder?.id === item.id}
						on:click={() => pick(item)}
					>
						{@render icon(item)}
						<span class="min-w-0 flex-1 truncate text-start">{item.name}</span>
						{#if folder?.id === item.id}<Check className="size-3! shrink-0" />{/if}
					</button>
				{:else}
					<div class="px-2 py-1 text-xs text-base-400 dark:text-base-500">
						{options ? $i18n.t('No folders found') : $i18n.t('Loading...')}
					</div>
				{/each}
			</div>
		</DropdownMenu>
	</Dropdown>
{/if}
