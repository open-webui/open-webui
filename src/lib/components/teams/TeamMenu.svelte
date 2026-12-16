<script lang="ts">
	import { getContext } from 'svelte';

	import type { Team } from '$lib/apis/teams';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import TeamIcon from '$lib/components/teams/TeamIcon.svelte';
	import ArrowTurnDownRight from '$lib/components/icons/ArrowTurnDownRight.svelte';
	import Check from '$lib/components/icons/Check.svelte';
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
	export let onMove: ((parentId: string | null) => void) | null = null;
	export let parentId: string | null = null;
	export let moveTargets: Team[] = [];
	// Beside a page title it opens leftward; in the sidebar it opens rightward, as FolderMenu does.
	export let align: 'start' | 'end' = 'end';

	let show = false;

	const row =
		'flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900';
	const divider = 'border-base-50/30 dark:border-base-800/30 mx-1 my-0.5';
</script>

<Dropdown closeOnSelect bind:show {align}>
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
			{#if onMove && (parentId || moveTargets.length > 0)}
				<DropdownSub contentClass="select-none z-50 max-h-52 overflow-y-auto scrollbar-hidden">
					<button slot="trigger" type="button" class={row}>
						<ArrowTurnDownRight className="size-3.5" />
						<div class="flex items-center">{$i18n.t('Move')}</div>
					</button>

					{#if parentId}
						<button
							type="button"
							class={row}
							on:click={() => {
								show = false;
								onMove?.(null);
							}}
						>
							<div class="flex items-center">{$i18n.t('No parent')}</div>
						</button>
					{/if}
					{#each moveTargets as target (target.id)}
						<button
							type="button"
							class={row}
							disabled={target.id === parentId}
							on:click={() => {
								show = false;
								onMove?.(target.id);
							}}
						>
							<TeamIcon team={target} className="size-3.5 shrink-0" />
							<div class="min-w-0 flex-1 truncate text-start">{target.name}</div>
							{#if target.id === parentId}<Check className="size-3! shrink-0" />{/if}
						</button>
					{/each}
				</DropdownSub>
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
