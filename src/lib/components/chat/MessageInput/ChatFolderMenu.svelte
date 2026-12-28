<script lang="ts">
	import { getContext } from 'svelte';
	import type { Writable } from 'svelte/store';
	import { toast } from 'svelte-sonner';
	import { getAccessToken } from '$lib/stores/session';
	import { config, folders, machines, showSettings, user } from '$lib/stores';
	import { refreshFolderChatLists } from '$lib/stores/chatList';
	import type { FolderDetails } from '$lib/stores/folderStates';
	import { createNewFolder } from '$lib/apis/folders';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import FolderModal from '$lib/components/layout/Sidebar/Folders/FolderModal.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import MachineMenu from './MachineMenu.svelte';
	import Folder from '$lib/components/icons/Folder.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import SearchInput from './InputMenu/SearchInput.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let folderId: string | null;
	export let selectedMachineId: Pick<Writable<string | null>, 'subscribe' | 'set'>;
	export let machineLocked = false;
	export let disabled = false;

	let show = false;
	let creating = false;
	let query = '';
	let tab = '';
	let menuHeight = 0;

	$: showMachineSetup =
		$user?.role === 'admin' &&
		$config?.features?.enable_tool_servers &&
		$machines &&
		!$machines.some((machine) => machine.id);
	$: if ($showSettings) show = false;

	$: selected = ($folders as FolderDetails[]).find((folder) => folder.id === folderId);
	$: needle = query.trim().toLowerCase();
	// Offer the same destinations as the chat's Move menu.
	$: matches = ($folders as FolderDetails[]).filter(
		(folder) => folder.user_id === $user?.id && folder.name.toLowerCase().includes(needle)
	);

	const select = (id: string | null) => {
		show = false;
		if (!disabled) folderId = id;
	};

	const create = async (form: Parameters<typeof createNewFolder>[1]) => {
		const name = form.name?.trim();
		if (!name) {
			toast.error($i18n.t('Folder name cannot be empty.'));
			return false;
		}
		const folder = await createNewFolder(getAccessToken(), { ...form, name }).catch((error) => {
			toast.error(String(error));
			return null;
		});
		if (!folder) return false;
		await refreshFolderChatLists(null);
		select(folder.id);
		return true;
	};
</script>

<Dropdown
	bind:show
	role="dialog"
	ariaLabel={tab === 'terminal' ? $i18n.t('Machines') : $i18n.t('Folder')}
	onOpenChange={() => {
		query = '';
		tab = '';
	}}
>
	<button
		type="button"
		{disabled}
		aria-label={selected ? `${$i18n.t('Folder')}: ${selected.name}` : $i18n.t('Choose a folder')}
		class="flex h-7 min-w-0 max-w-[45%] items-center gap-1.5 rounded-lg px-1.5 text-[0.8125rem] text-base-600 transition-colors hover:bg-base-50/40 disabled:opacity-50 dark:text-base-300 dark:hover:bg-base-800/40"
	>
		<Folder className="size-3.5 shrink-0" strokeWidth="1.75" />
		<span class="truncate">{selected?.name ?? $i18n.t('Folder')}</span>
		<ChevronDown className="size-2.5 shrink-0" strokeWidth="2.5" />
	</button>
	<!-- Keep the folder menu anchored when switching to the shorter machine list. -->
	<div slot="content" bind:offsetHeight={menuHeight}>
		<DropdownMenu
			className="w-60 max-w-[calc(100vw-2rem)]"
			style={tab === 'terminal' ? `min-height: ${menuHeight}px` : ''}
		>
			{#if tab === ''}
				<SearchInput bind:value={query} placeholder={$i18n.t('Search folders')} />
				<hr class="border-base-50/30 dark:border-base-800/30" />
				<div class="dropdown-items max-h-52 overflow-y-auto scrollbar-thin">
					{#if folderId && !needle}
						<button type="button" on:click={() => select(null)}>
							<Folder />{$i18n.t('No folder')}
						</button>
					{/if}
					{#each matches as folder (folder.id)}
						<button type="button" on:click={() => select(folder.id)}>
							<Folder className="size-3.5 shrink-0" strokeWidth="1.75" />
							<span class="min-w-0 flex-1 truncate text-start">{folder.name}</span>
							{#if folder.id === folderId}<Check className="size-3! shrink-0" />{/if}
						</button>
					{:else}
						{#if needle || showMachineSetup}
							<div class="px-2 py-1 text-xs text-base-500">{$i18n.t('No folders found')}</div>
						{/if}
					{/each}
				</div>
				{#if matches.length || folderId || needle || showMachineSetup}
					<hr class="border-base-50/30 dark:border-base-800/30" />
				{/if}
				<button
					type="button"
					on:click={() => {
						show = false;
						creating = true;
					}}
				>
					<Plus />{$i18n.t('New Folder')}
				</button>
			{/if}
			{#if showMachineSetup}
				<MachineMenu
					inMenu
					bind:tab
					{selectedMachineId}
					locked={machineLocked}
					showDirectory={false}
				/>
			{/if}
		</DropdownMenu>
	</div>
</Dropdown>

{#if creating}
	<FolderModal bind:show={creating} onSubmit={create} />
{/if}
