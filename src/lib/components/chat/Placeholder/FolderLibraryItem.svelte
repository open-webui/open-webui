<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { toast } from 'svelte-sonner';

	import dayjs from '$lib/dayjs';
	import { user } from '$lib/stores';
	import { isPinned, pins, togglePin } from '$lib/stores/pins';
	import { refreshFolderChatLists } from '$lib/stores/chatList';
	import { updateCanvasFolderId } from '$lib/apis/canvases';
	import { updateArtifactFolderId } from '$lib/apis/artifacts';
	import type { FolderLibraryItem } from '$lib/apis/folders';
	import { capitalizeFirstLetter, formatDateDetails, formatShortDate } from '$lib/utils';

	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import MoveToFolder from '$lib/components/common/MoveToFolder.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import CanvasIcon from '$lib/components/icons/Canvas.svelte';
	import ArtifactIcon from '$lib/components/icons/Cube.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import Pin from '$lib/components/icons/Pin.svelte';
	import PinSlash from '$lib/components/icons/PinSlash.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	/** A canvas or artifact's row in a folder's library, laid out as a note's row. */
	export let item: FolderLibraryItem;
	export let href: string;
	export let onOpen: (href: string) => void;
	/** Null when the user may not delete it. */
	export let onDelete: (() => void) | null = null;
	export let onChange: () => Promise<void> = async () => {};

	let menu: Dropdown;
	let menuOpen = false;

	$: isCanvas = item.type === 'canvas';
	$: pinType = isCanvas ? ('canvas' as const) : ('artifact' as const);

	const moveHandler = async (folderId: string | null) => {
		menu.close();
		const previous = item.folder_id;
		const moved = await (isCanvas ? updateCanvasFolderId : updateArtifactFolderId)(
			getAccessToken(),
			item.id,
			folderId
		).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (!moved) return;

		toast.success(
			isCanvas ? $i18n.t('Canvas moved successfully') : $i18n.t('Artifact moved successfully')
		);
		await onChange();
		// The folder pages on screen load their lists again.
		for (const id of [previous, folderId]) if (id) void refreshFolderChatLists(id);
	};

	const clickHandler = (event: MouseEvent) => {
		if ((event.target as Element).closest('a, button, [role="menu"]')) return;
		if (window.getSelection()?.toString()) return;
		onOpen(href);
	};
</script>

<!-- svelte-ignore a11y_click_events_have_key_events a11y_no_noninteractive_element_interactions -->
<li
	data-library-item
	class="group flex min-h-8 w-full cursor-pointer items-center gap-2 rounded-xl px-2 py-[0.375rem] text-start transition hover:bg-base-50 focus-within:bg-base-50 dark:hover:bg-base-900 dark:focus-within:bg-base-900"
	on:click={clickHandler}
>
	<div class="flex min-w-0 flex-1 items-center gap-2">
		<span
			class="flex size-4 shrink-0 items-center justify-center text-base-400 dark:text-base-500"
			title={isCanvas ? $i18n.t('Canvas') : $i18n.t('Artifact')}
		>
			{#if isCanvas}
				<CanvasIcon className="size-3.5" />
			{:else}
				<ArtifactIcon className="size-3.5" />
			{/if}
		</span>
		<Tooltip content={item.title} className="min-w-0" placement="top-start">
			<a
				{href}
				dir="auto"
				class="focus-ring block h-[1.25rem] truncate rounded text-[0.8125rem] leading-5 text-base-800 group-hover:underline focus-visible:underline dark:text-base-200"
				on:click={(event) => {
					if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
					event.preventDefault();
					onOpen(href);
				}}>{item.title}</a
			>
		</Tooltip>
	</div>

	<div class="ms-2 flex shrink-0 items-center justify-end gap-3">
		<span
			class="hidden min-w-0 max-w-44 items-center gap-1.75 text-[0.6875rem] leading-5 text-base-500 md:flex"
		>
			<ProfileImage
				src={item.user?.id ? `/api/v1/users/${item.user.id}/profile/image` : '/user.png'}
				className="size-4 shrink-0 rounded-full!"
			/>
			<span class="min-w-0 max-w-24 truncate">
				{capitalizeFirstLetter(item.user?.name ?? $i18n.t('Deleted User'))}
			</span>
		</span>

		<!-- The menu takes the date's place on hover, so nothing shifts. -->
		<div
			class="date-slot relative flex w-14 shrink-0 items-center justify-end"
			class:open={menuOpen}
		>
			<Tooltip
				as="span"
				className="row-date flex shrink-0"
				placement="top-end"
				content={formatDateDetails(item.updated_at / 1000000000, $i18n.language)}
			>
				<time
					class="w-14 text-end text-[0.6875rem] whitespace-nowrap tabular-nums text-base-400 dark:text-base-500"
					datetime={dayjs(item.updated_at / 1000000).toISOString()}
					>{formatShortDate(item.updated_at / 1000000000, $i18n.language)}</time
				>
			</Tooltip>
			<div class="row-menu absolute inset-y-0 end-0 flex items-center">
				<Dropdown bind:this={menu} bind:show={menuOpen} align="end" closeOnSelect>
					<button
						class="flex size-5 shrink-0 items-center justify-center rounded-lg text-base-400 transition hover:text-base-700 dark:text-base-500 dark:hover:text-base-200"
						type="button"
						data-focus-row={item.id}
						aria-label={$i18n.t('More')}
					>
						<EllipsisHorizontal className="size-3.5" />
					</button>
					<DropdownMenu slot="content" className="w-40">
						<button type="button" on:click={() => togglePin(getAccessToken(), pinType, item.id)}>
							{#if isPinned($pins, pinType, item.id)}
								<PinSlash className="size-3.5" />
								<span class="flex-1 text-start">{$i18n.t('Unpin')}</span>
							{:else}
								<Pin className="size-3.5" />
								<span class="flex-1 text-start">{$i18n.t('Pin to Sidebar')}</span>
							{/if}
						</button>
						{#if item.user_id === $user?.id}
							<MoveToFolder folderId={item.folder_id} onMove={moveHandler} />
						{/if}
						{#if onDelete}
							<hr class="border-base-50/30 dark:border-base-800/30" />
							<button type="button" on:click={() => onDelete?.()}>
								<GarbageBin className="size-3.5" />
								<span class="flex-1 text-start">{$i18n.t('Delete')}</span>
							</button>
						{/if}
					</DropdownMenu>
				</Dropdown>
			</div>
		</div>
	</div>
</li>

<style>
	/* As in a note's row: the menu replaces the date on hover, focus or while open; touch shows the menu. */
	@media (hover: hover) {
		.date-slot:not(.open) .row-menu {
			opacity: 0;
			pointer-events: none;
		}
		:global([data-library-item]:hover) .date-slot .row-menu,
		:global([data-library-item]:focus-within) .date-slot .row-menu {
			opacity: 1;
			pointer-events: auto;
		}
		.date-slot.open :global(.row-date),
		:global([data-library-item]:hover) .date-slot :global(.row-date),
		:global([data-library-item]:focus-within) .date-slot :global(.row-date) {
			opacity: 0;
		}
	}
	@media (hover: none) {
		.date-slot :global(.row-date) {
			opacity: 0;
		}
	}
</style>
