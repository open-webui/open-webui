<script lang="ts">
	import { getContext, onMount, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { getCwd, setCwd, type MachineTarget } from '$lib/apis/machines';
	import { loadRecentFolders, rememberRecentFolder } from '$lib/apis/machines/recentFolders';
	import { selectedFolder, showFileNav } from '$lib/stores';
	import type { MachineContext } from '$lib/types';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import Folder from '$lib/components/icons/Folder.svelte';
	import FolderOpen from '$lib/components/icons/FolderOpen.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import { fly } from 'svelte/transition';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import SearchInput from './InputMenu/SearchInput.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import { machineIdOf } from '$lib/utils/machines';

	const i18n = getContext<any>('i18n');
	export let target: MachineTarget;
	export let chatId: string | null = null;
	export let userId: string;
	export let machineContext: MachineContext | null = null;
	export let disabled = false;
	export let inMenu = false;
	export let tab = '';
	const closeMenu = () => {
		show = false;
		if (inMenu) tab = '';
	};
	export let onSelect: (path: string) => Promise<void> = async () => {};

	let show = false;
	let showPicker = false;
	let search = '';
	let cwd = '';
	let recent: string[] = [];
	let saving = false;
	let disposed = false;
	let home = '';
	let historyError = '';
	let historyVersion = 0;
	let initialization: Promise<void>;
	const folderName = (path: string) => path.replace(/\/+$/, '').split('/').pop() || '/';
	const normalize = (path: string) => path.replace(/\/+$/, '') || '/';

	$: if (machineContext?.machineId === target.selector) cwd = machineContext.currentDirectory;
	$: directory = cwd;
	$: options = [...new Set([directory, ...recent].filter(Boolean).map(normalize))].filter((path) =>
		path.toLowerCase().includes(search.trim().toLowerCase())
	);
	$: if (disabled && (show || (inMenu && tab === 'directory'))) closeMenu();
	$: if (disabled && showPicker) showPicker = false;

	async function refreshRecentFolders() {
		const version = ++historyVersion;
		try {
			await initialization;
			if (disposed) return;
			if (!home) {
				const result = await getCwd(target);
				if (disposed) return;
				home = result?.home ?? '';
			}
			if (!home) throw new Error('Machine home is unavailable');
			const paths = await loadRecentFolders(target, home, userId);
			if (disposed || version !== historyVersion) return;
			recent = paths;
			historyError = '';
		} catch {
			if (!disposed && version === historyVersion)
				historyError = $i18n.t('Failed to load recent folders');
		}
	}

	onMount(() => {
		if (!chatId && machineContext?.machineId !== target.selector) {
			machineContext = {
				machineId: target.selector,
				currentDirectory:
					machineIdOf($selectedFolder?.data) === target.selector
						? ($selectedFolder.data.working_directory ?? '')
						: ''
			};
		}
		const selectedContext = machineContext?.machineId === target.selector ? machineContext : null;
		if (selectedContext) cwd = selectedContext.currentDirectory;
		initialization = getCwd(target).then((result) => {
			if (disposed) return;
			home = result?.home ?? '';
			// A new chat ID remounts this menu before its session cwd may be ready.
			if (chatId && !selectedContext) cwd = result?.cwd ?? '';
		});
		if (inMenu && tab === 'directory') void refreshRecentFolders();
	});
	onDestroy(() => (disposed = true));

	async function selectDirectory(path: string) {
		if (disabled || saving) return;
		saving = true;
		// A draft has no machine session yet; submission applies this choice after creating the chat.
		const result = chatId ? await setCwd(target, path) : { cwd: path || home };
		if (disposed) return;
		if (!result?.cwd) {
			saving = false;
			toast.error($i18n.t('Failed to load folder'));
			return;
		}
		// An empty path resets the machine to its default directory.
		cwd = path ? result.cwd : '';
		machineContext = { machineId: target.selector, currentDirectory: cwd };
		try {
			await onSelect(cwd);
		} catch (error) {
			toast.error(String(error));
		}
		if (disposed) return;
		if (cwd) {
			recent = [
				normalize(cwd),
				...recent.filter((entry) => normalize(entry) !== normalize(cwd))
			].slice(0, 8);
		}
		// Ignore history reads started before this selection.
		++historyVersion;
		if (cwd) {
			try {
				await initialization;
				if (disposed) return;
				await rememberRecentFolder(target, home, userId, cwd);
				if (disposed) return;
				historyError = '';
			} catch {
				if (disposed) return;
				historyError = $i18n.t('Failed to save recent folders');
				toast.error(historyError);
			}
		}
		saving = false;
		closeMenu();
		showPicker = false;
	}
</script>

{#snippet menuItems()}
	<SearchInput bind:value={search} placeholder={$i18n.t('Search folders')} />
	<hr class="mx-1 my-0.5 border-base-50/30 dark:border-base-800/30" />
	{#if options.length > 0 && historyError}
		<div role="status" class="px-2 py-1 text-[0.6875rem] text-base-500 dark:text-base-400">
			{historyError}
		</div>
	{/if}
	<div role="menu" aria-label={$i18n.t('Working Directory')}>
		<button
			type="button"
			role="menuitemradio"
			aria-checked={!directory}
			disabled={saving || disabled}
			class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] font-normal cursor-pointer disabled:cursor-not-allowed disabled:opacity-40 {!directory
				? 'bg-base-50/40 dark:bg-base-800/40'
				: 'hover:bg-base-50/40 dark:hover:bg-base-800/40'}"
			on:click={() => selectDirectory('')}
		>
			<Folder className="size-3.5 shrink-0" strokeWidth="2" />
			<span class="flex-1 text-start">{$i18n.t('No folder')}</span>
			{#if !directory}
				<Check
					className="size-3.5 shrink-0 text-emerald-600 dark:text-emerald-400"
					strokeWidth="2"
				/>
			{/if}
		</button>
		{#if options.length > 0}
			<div
				class="px-2 py-1 text-[0.625rem] font-normal text-base-400 dark:text-base-500 uppercase tracking-wider"
			>
				{$i18n.t('Recently Used')}
			</div>
			<div class="max-h-[8.4375rem] overflow-y-auto overflow-x-hidden scrollbar-thin">
				{#each options as path}
					{@const selected = !!directory && normalize(directory) === path}
					<div
						class="group/directory relative rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
					>
						<button
							type="button"
							role="menuitemradio"
							aria-checked={selected}
							disabled={saving || disabled}
							title={path}
							class="flex h-[1.6875rem] w-full items-center justify-between gap-2 rounded-xl ps-2 {selected
								? 'pe-14'
								: 'pe-8'} text-[0.8125rem] font-normal cursor-pointer disabled:cursor-not-allowed disabled:opacity-40 {selected
								? 'bg-base-50/40 dark:bg-base-800/40'
								: 'hover:bg-base-50/40 dark:hover:bg-base-800/40'}"
							on:click={() => selectDirectory(path)}
						>
							<div class="flex min-w-0 flex-1 items-center gap-2">
								<Folder className="size-3.5 shrink-0" strokeWidth="2" />
								<span class="truncate">{folderName(path)}</span>
							</div>
							{#if selected}
								<Check
									className="absolute end-2 size-3.5 shrink-0 text-emerald-600 dark:text-emerald-400"
									strokeWidth="2"
								/>
							{/if}
						</button>
						<div
							class="absolute inset-y-0 {selected
								? 'end-6'
								: 'end-1'} flex items-center opacity-0 pointer-events-none transition-opacity group-hover/directory:opacity-100 group-hover/directory:pointer-events-auto group-focus-within/directory:opacity-100 group-focus-within/directory:pointer-events-auto"
						>
							<Tooltip content={$i18n.t('Open folder')} placement="top">
								<button
									type="button"
									role="menuitem"
									aria-label={$i18n.t('Open folder')}
									disabled={saving || disabled}
									class="flex size-6 shrink-0 items-center justify-center rounded-lg text-base-400 hover:text-base-700 dark:hover:text-base-200 focus-visible:outline focus-visible:outline-2 disabled:cursor-not-allowed disabled:opacity-40"
									on:click|stopPropagation={() => {
										closeMenu();
										showFileNav.set({
											machineId: target.selector,
											directory: path,
											chatId
										});
									}}><FolderOpen className="size-3.5" /></button
								>
							</Tooltip>
						</div>
					</div>
				{/each}
			</div>
		{/if}
		<hr class="mx-1 my-0.5 border-base-50/30 dark:border-base-800/30" />
		<button
			type="button"
			role="menuitem"
			disabled={saving || disabled}
			class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] font-normal cursor-pointer hover:bg-base-50/40 disabled:cursor-not-allowed disabled:opacity-40 dark:hover:bg-base-800/40"
			on:click={() => {
				closeMenu();
				showPicker = true;
			}}
		>
			<FolderOpen className="size-3.5 shrink-0" strokeWidth="2" />
			<span>{$i18n.t('Open folder')}</span>
		</button>
	</div>
{/snippet}

{#if inMenu}
	{#if tab === ''}
		<div in:fly={{ x: -20, duration: 150 }}>
			<button
				type="button"
				role="menuitem"
				disabled={disabled || saving}
				class="flex w-full min-w-0 gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal cursor-pointer rounded-xl text-start hover:bg-base-50/40 dark:hover:bg-base-800/40 disabled:cursor-not-allowed disabled:opacity-40"
				on:click={() => {
					tab = 'directory';
					search = '';
					void refreshRecentFolders();
				}}
			>
				<Folder className="size-3.5 shrink-0" strokeWidth="2" />
				<span class="flex-1 truncate"
					>{directory ? folderName(directory) : $i18n.t('Working Directory')}</span
				>
				<div class="text-base-500"><ChevronRight /></div>
			</button>
		</div>
	{:else if tab === 'directory'}
		<div class="flex min-h-0 flex-col overflow-hidden" in:fly={{ x: 20, duration: 150 }}>
			<div role="menu" class="shrink-0">
				<button
					role="menuitem"
					class="flex w-full shrink-0 justify-between gap-2 items-center h-[1.6875rem] px-2 text-[0.8125rem] font-normal select-none cursor-pointer rounded-xl hover:bg-base-50/40 dark:hover:bg-base-800/40"
					on:click={() => {
						tab = '';
					}}
				>
					<ChevronLeft />
					<div class="flex items-center w-full justify-between">
						<div>{$i18n.t('Working Directory')}</div>
					</div>
				</button>
			</div>
			<div class="min-h-0 overflow-y-auto overflow-x-hidden scrollbar-thin">
				{@render menuItems()}
			</div>
		</div>
	{/if}
{:else}
	<div data-working-directory-control class="flex items-center">
		<Dropdown
			role="dialog"
			ariaLabel={$i18n.t('Working Directory')}
			bind:show
			align="start"
			onOpenChange={(open) => {
				search = '';
				if (open) void refreshRecentFolders();
			}}
		>
			<Tooltip content={directory || $i18n.t('Working Directory')} placement="top">
				<button
					type="button"
					disabled={disabled || saving}
					aria-label={directory
						? `${$i18n.t('Choose working directory')}: ${folderName(directory)}`
						: $i18n.t('Choose working directory')}
					class="flex h-7 min-w-7 items-center justify-center gap-1.5 rounded-lg px-1.5 text-[0.8125rem] transition-colors enabled:hover:bg-base-50/40 dark:enabled:hover:bg-base-800/40 {disabled ||
					saving
						? 'cursor-not-allowed opacity-40 text-base-400 dark:text-base-600'
						: directory
							? 'cursor-pointer text-base-600 hover:text-base-700 dark:text-base-300 dark:hover:text-base-200'
							: 'cursor-pointer text-base-400 hover:text-base-600 dark:text-base-500 dark:hover:text-base-300'}"
				>
					<Folder className="size-3.5 shrink-0" strokeWidth="2" />
					{#if directory}
						<span data-input-label class="truncate max-w-[9.375rem]"
							>{directory ? folderName(directory) : $i18n.t('Working Directory')}</span
						>
					{/if}
				</button>
			</Tooltip>
			<div slot="content">
				<DropdownMenu className="w-60 max-w-[calc(100vw-2rem)]">
					{@render menuItems()}
				</DropdownMenu>
			</div>
		</Dropdown>
	</div>
{/if}

{#if showPicker}
	<Modal bind:show={showPicker} ariaLabel={$i18n.t('Choose working directory')} size="md">
		<div class="px-2 py-4">
			<div class="mb-3 flex items-center justify-between px-2 text-sm">
				<h2>{$i18n.t('Choose working directory')}</h2>
				<button
					type="button"
					aria-label={$i18n.t('Close')}
					class="text-base-500 hover:text-base-900 dark:hover:text-base-100"
					on:click={() => (showPicker = false)}
				>
					<XMark className="size-4" />
				</button>
			</div>
			<div class="h-[60dvh] min-h-0" aria-busy={saving}>
				{#await import('../FileNav.svelte') then { default: FileNav }}
					<FileNav
						machineId={target.selector}
						{chatId}
						initialDirectory={directory || null}
						manageFileRequests={false}
						showTerminalDock={false}
						onSelectDirectory={selectDirectory}
					/>
				{/await}
			</div>
		</div>
	</Modal>
{/if}
