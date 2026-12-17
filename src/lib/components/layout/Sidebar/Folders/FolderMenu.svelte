<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, createEventDispatcher } from 'svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const dispatch = createEventDispatcher();

	import { folders, settings, user } from '$lib/stores';
	import { isPinned, pins, togglePin } from '$lib/stores/pins';
	import type { FolderDetails } from '$lib/stores/folderStates';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import MoveToFolder from '$lib/components/common/MoveToFolder.svelte';
	import EditPencil from '../icons/EditPencil.svelte';
	import FolderIcon from '$lib/components/icons/Folder.svelte';
	import NotesIcon from '../icons/Notes.svelte';
	import TrashIcon from '../icons/Trash.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Download from '../icons/Download.svelte';
	import CheckIcon from '$lib/components/icons/Check.svelte';
	import ShareIcon from '../icons/Share.svelte';
	import PinIcon from '../icons/Pin.svelte';
	import PinSlashIcon from '../icons/PinSlash.svelte';
	import SectionIcon from '../icons/Section.svelte';

	export let folderId: string;
	/** Leaves only what someone who can't change the folder may do. */
	export let readOnly = false;
	export let align: 'start' | 'end' = 'start';
	export let onNewChat = () => {};
	/** Shown only when the user can make notes. */
	export let onNewNote: (() => void) | null = null;
	export let onEdit = () => {};
	export let onExport = () => {};
	export let onDelete = () => {};
	export let onCreateSubFolder = () => {};
	export let onMarkAllRead = () => {};
	/** Shown only when the caller allows sharing this folder. */
	export let onShare: (() => void) | null = null;
	export let onMove: ((parentId: string | null) => void) | null = null;
	/** Shown only when the folder can go in a section of yours. */
	export let onSection: ((sectionId?: string) => void) | null = null;

	let show = false;

	$: folderById = new Map(($folders as FolderDetails[]).map((folder) => [folder.id, folder]));
	$: excludeIds = ($folders as FolderDetails[])
		.filter((folder) => {
			const seen = new Set<string>();
			let current: FolderDetails | undefined = folder;
			while (current && !seen.has(current.id)) {
				if (current.id === folderId) return true;
				seen.add(current.id);
				current = current.parent_id ? folderById.get(current.parent_id) : undefined;
			}
			return false;
		})
		.map((folder) => folder.id);

	$: sections = $settings?.folderSections ?? [];
	// A folder moved inside another one stays listed in its section, but isn't shown there
	$: currentSection = folderById.has(folderById.get(folderId)?.parent_id ?? '')
		? undefined
		: sections.find((section) => section.folderIds.includes(folderId));
</script>

<Dropdown
	closeOnSelect
	bind:show
	{align}
	onOpenChange={(state) => {
		if (state === false) {
			dispatch('close');
		}
	}}
>
	<Tooltip content={$i18n.t('More')}>
		<button
			aria-label={$i18n.t('Folder options')}
			on:click={(e) => {
				e.stopPropagation();
				show = !show;
			}}
		>
			<slot />
		</button>
	</Tooltip>

	<div slot="content">
		<!-- Grouped: create, manage the folder, read state, then delete on its own. -->
		<DropdownMenu className="min-w-[10.625rem]">
			{#if !readOnly}
				<button
					class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
					on:click={onNewChat}
				>
					<EditPencil className="size-3.5" />
					<div class="flex items-center">{$i18n.t('New Chat')}</div>
				</button>
				{#if onNewNote}
					<button
						class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
						on:click={() => onNewNote?.()}
					>
						<NotesIcon className="size-3.5" strokeWidth="1.5" />
						<div class="flex items-center">{$i18n.t('New Note')}</div>
					</button>
				{/if}
				<button
					class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
					on:click={() => onCreateSubFolder()}
				>
					<FolderIcon className="size-3.5" />
					<div class="flex items-center">{$i18n.t('Create Folder')}</div>
				</button>

				<hr class="border-base-50/30 dark:border-base-800/30 mx-1 my-0.5" />
			{/if}

			<button
				class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
				on:click={() => togglePin(getAccessToken(), 'folder', folderId)}
			>
				{#if isPinned($pins, 'folder', folderId)}
					<PinSlashIcon className="size-3.5" strokeWidth="1.5" />
					<div class="flex items-center">{$i18n.t('Unpin')}</div>
				{:else}
					<PinIcon className="size-3.5" strokeWidth="1.5" />
					<div class="flex items-center">{$i18n.t('Pin to Sidebar')}</div>
				{/if}
			</button>
			{#if !readOnly}
				<button
					class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
					on:click={() => onEdit()}
				>
					<EditPencil className="size-3.5" />
					<div class="flex items-center">{$i18n.t('Edit')}</div>
				</button>
				{#if onMove}
					<MoveToFolder
						folderId={folderById.get(folderId)?.parent_id ?? null}
						{excludeIds}
						onMove={(parentId) => {
							show = false;
							onMove?.(parentId);
						}}
					/>
				{/if}
			{/if}
			<!-- Sections are personal, so a read-only folder goes in them too. -->
			{#if onSection && sections.length > 0}
				<DropdownSub contentClass="select-none z-50 max-h-52 overflow-y-auto scrollbar-hidden">
					<button
						slot="trigger"
						type="button"
						class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer"
					>
						<SectionIcon className="size-3.5" />
						<div class="flex items-center">{$i18n.t('Section')}</div>
					</button>

					{#if currentSection}
						<button
							type="button"
							on:click={() => {
								show = false;
								onSection?.();
							}}
						>
							{$i18n.t('No section')}
						</button>
					{/if}
					{#each sections as section (section.id)}
						<button
							type="button"
							role="menuitemradio"
							aria-checked={section.id === currentSection?.id}
							on:click={() => {
								show = false;
								if (section.id !== currentSection?.id) onSection?.(section.id);
							}}
						>
							<span class="min-w-0 flex-1 truncate text-start">{section.name}</span>
							{#if section.id === currentSection?.id}<CheckIcon className="size-3! shrink-0" />{/if}
						</button>
					{/each}
				</DropdownSub>
			{/if}
			{#if !readOnly}
				{#if onShare}
					<button
						class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
						on:click={() => onShare?.()}
					>
						<ShareIcon className="size-3.5" strokeWidth="1.5" />
						<div class="flex items-center">{$i18n.t('Share')}</div>
					</button>
				{/if}
				{#if $user?.role === 'admin' || ($user?.permissions?.chat?.export ?? true)}
					<button
						class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
						on:click={() => onExport()}
					>
						<Download className="size-3.5" />
						<div class="flex items-center">{$i18n.t('Export')}</div>
					</button>
				{/if}
			{/if}

			<hr class="border-base-50/30 dark:border-base-800/30 mx-1 my-0.5" />

			<button
				class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
				on:click={() => onMarkAllRead()}
			>
				<CheckIcon className="size-3.5" />
				<div class="flex items-center">{$i18n.t('Mark all as read')}</div>
			</button>

			{#if !readOnly}
				<hr class="border-base-50/30 dark:border-base-800/30 mx-1 my-0.5" />

				<button
					class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
					on:click={() => onDelete()}
				>
					<TrashIcon className="size-3.5" />
					<div class="flex items-center">{$i18n.t('Delete')}</div>
				</button>
			{/if}
		</DropdownMenu>
	</div>
</Dropdown>
