<script lang="ts">
	import { getContext } from 'svelte';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import EditPencil from '$lib/components/layout/Sidebar/icons/EditPencil.svelte';
	import TrashIcon from '$lib/components/layout/Sidebar/icons/Trash.svelte';
	import LogOut from '$lib/components/layout/Sidebar/icons/LogOut.svelte';
	import Archive from '$lib/components/icons/Archive.svelte';
	import FolderAlt from '$lib/components/icons/FolderAlt.svelte';

	const i18n = getContext<any>('i18n');

	// Each action shows only when the caller passes it, like FolderMenu's optional items.
	export let onNewFolder: (() => void) | null = null;
	export let onEdit: (() => void) | null = null;
	export let onArchive: (() => void) | null = null;
	export let onUnarchive: (() => void) | null = null;
	export let onLeave: (() => void) | null = null;
	export let onDelete: (() => void) | null = null;
	// Beside a page title it opens leftward; in the sidebar it opens rightward, as FolderMenu does.
	export let align: 'start' | 'end' = 'end';

	const row =
		'flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900';
	const divider = 'border-base-50/30 dark:border-base-800/30 mx-1 my-0.5';
</script>

<Dropdown closeOnSelect {align}>
	<Tooltip content={$i18n.t('More')}>
		<button aria-label={$i18n.t('More')}>
			<slot />
		</button>
	</Tooltip>

	<div slot="content">
		<!-- Grouped like FolderMenu: create, manage the team, then leaving and deleting on their own. -->
		<DropdownMenu className="min-w-[10.625rem]">
			{#if onNewFolder}
				<button class={row} on:click={onNewFolder}>
					<FolderAlt className="size-3.5" />
					<div class="flex items-center">{$i18n.t('New Folder')}</div>
				</button>
			{/if}
			{#if onNewFolder && (onEdit || onArchive || onUnarchive)}
				<hr class={divider} />
			{/if}
			{#if onEdit}
				<button class={row} on:click={onEdit}>
					<EditPencil className="size-3.5" />
					<div class="flex items-center">{$i18n.t('Edit')}</div>
				</button>
			{/if}
			{#if onArchive}
				<button class={row} on:click={onArchive}>
					<Archive className="size-3.5" />
					<div class="flex items-center">{$i18n.t('Archive')}</div>
				</button>
			{/if}
			{#if onUnarchive}
				<button class={row} on:click={onUnarchive}>
					<Archive className="size-3.5" />
					<div class="flex items-center">{$i18n.t('Unarchive')}</div>
				</button>
			{/if}
			{#if (onLeave || onDelete) && (onNewFolder || onEdit || onArchive || onUnarchive)}
				<hr class={divider} />
			{/if}
			{#if onLeave}
				<button class={row} on:click={onLeave}>
					<LogOut className="size-3.5" />
					<div class="flex items-center">{$i18n.t('Leave')}</div>
				</button>
			{/if}
			{#if onDelete}
				<button class={row} on:click={onDelete}>
					<TrashIcon className="size-3.5" />
					<div class="flex items-center">{$i18n.t('Delete')}</div>
				</button>
			{/if}
		</DropdownMenu>
	</div>
</Dropdown>
