<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext } from 'svelte';

	import { chatId, mobile, showSidebar } from '$lib/stores';
	import { movePin, pinnedItems, togglePin, type PinnedItem } from '$lib/stores/pins';
	import type { PinType } from '$lib/apis/pins';

	import Emoji from '$lib/components/common/Emoji.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import ArtifactIcon from '$lib/components/icons/Cube.svelte';
	import CanvasIcon from '$lib/components/icons/Canvas.svelte';
	import FolderIcon from '$lib/components/icons/Folder.svelte';
	import ChatItem from './ChatItem.svelte';
	import NotesIcon from './icons/Notes.svelte';
	import XMarkIcon from './icons/XMark.svelte';

	const i18n: typeof i18nType = getContext('i18n');

	export let selectedChatId: string | null = null;
	export let shiftKey = false;
	export let onChange: () => void = () => {};
	export let onReadStateChange: (data: Record<string, unknown>) => void = () => {};
	export let onTag: (type: string, name: string, chatId: string) => void = () => {};

	const paths: Record<PinType, string> = {
		folder: 'folders',
		note: 'notes',
		canvas: 'canvases',
		artifact: 'artifacts'
	};

	const clickHandler = (type: PinType) => {
		if (type !== 'folder') {
			selectedChatId = null;
			chatId.set('');
		}
		if ($mobile) showSidebar.set(false);
	};

	// Drag data can't be read until the drop.
	let draggedId: string | null = null;
	let dropTarget: { id: string; position: 'before' | 'after' } | null = null;

	const onDragStart = (event: DragEvent, item: Exclude<PinnedItem, { type: 'chat' }>) => {
		event.dataTransfer?.setData(
			'text/plain',
			JSON.stringify({ type: item.type, id: item.id, title: item.title })
		);
		event.dataTransfer?.setData('application/x-open-webui-drag', '');
	};

	const onDragOver = (event: DragEvent & { currentTarget: HTMLElement }, id: string) => {
		// Anything from outside the list is the section's to pin.
		if (!draggedId) return;
		event.preventDefault();
		event.stopPropagation();
		if (id === draggedId) {
			dropTarget = null;
			return;
		}
		const rect = event.currentTarget.getBoundingClientRect();
		dropTarget = {
			id,
			position: event.clientY - rect.top < rect.height / 2 ? 'before' : 'after'
		};
	};

	const onDrop = (event: DragEvent) => {
		if (!draggedId) return;
		event.preventDefault();
		event.stopPropagation();
		if (dropTarget) void movePin(getAccessToken(), draggedId, dropTarget);
		draggedId = null;
		dropTarget = null;
	};
</script>

<div class="mt-0.5 pb-1.5 text-base-700 dark:text-base-300" role="list">
	{#each $pinnedItems as item (`${item.type}-${item.id}`)}
		<!-- A chat row handles its own drag and stops the event, so the list listens on the way down. -->
		<div
			class="relative"
			role="listitem"
			on:dragstart|capture={() => (draggedId = item.id)}
			on:dragend|capture={() => {
				draggedId = null;
				dropTarget = null;
			}}
			on:dragover={(event) => onDragOver(event, item.id)}
			on:dragleave={(event) => {
				if (!event.currentTarget.contains(event.relatedTarget as Node | null)) dropTarget = null;
			}}
			on:drop={onDrop}
		>
			{#if dropTarget?.id === item.id}
				<div
					class="pointer-events-none absolute inset-x-1 z-50 h-px rounded-[1px] bg-base-800/20 dark:bg-base-200/20 {dropTarget.position ===
					'before'
						? 'top-0'
						: 'bottom-0'}"
				></div>
			{/if}

			{#if item.type === 'chat'}
				<ChatItem
					id={item.id}
					title={item.chat.title}
					createdAt={item.chat.created_at}
					updatedAt={item.chat.updated_at}
					lastReadAt={item.chat.last_read_at}
					active={item.chat.active ?? false}
					pendingApproval={item.chat.pending_approval ?? false}
					{shiftKey}
					showIcon
					selected={selectedChatId === item.id}
					on:select={() => (selectedChatId = item.id)}
					on:unselect={() => (selectedChatId = null)}
					on:change={onChange}
					{onReadStateChange}
					on:tag={(e) => onTag(e.detail.type, e.detail.name, item.id)}
				/>
			{:else}
				<!-- svelte-ignore a11y-no-static-element-interactions -->
				<div
					class="flex items-center text-base-800 dark:text-base-200 relative group rounded-xl px-2 py-1.5 hover:bg-base-100 dark:hover:bg-base-900 transition"
					draggable={!$mobile}
					on:dragstart={(event) => onDragStart(event, item)}
				>
					<a
						class="grow min-w-0 flex items-center gap-2.5 text-[0.8125rem] leading-5"
						href={`/${paths[item.type]}/${item.id}`}
						on:click={() => clickHandler(item.type)}
						draggable="false"
					>
						<div class="shrink-0 self-center">
							{#if item.type === 'folder'}
								{#if item.icon}
									<Emoji className="size-3.5" shortCode={item.icon} />
								{:else}
									<FolderIcon className="size-3.5" strokeWidth="2" />
								{/if}
							{:else if item.type === 'note'}
								<NotesIcon className="size-3.5" strokeWidth="1.5" />
							{:else if item.type === 'canvas'}
								<CanvasIcon className="size-3.5" strokeWidth="1.5" />
							{:else}
								<ArtifactIcon className="size-3.5" strokeWidth="1.5" />
							{/if}
						</div>
						<div dir="auto" class="[text-align:match-parent] min-w-0 flex-1 truncate">
							{item.title}
						</div>
					</a>
					<Tooltip content={$i18n.t('Unpin')} className="flex items-center">
						<button
							class="hover-reveal self-center py-0.5 rounded-lg transition hover:text-base-900 dark:hover:text-base-100 text-base-500 dark:text-base-400 px-0"
							type="button"
							on:click|preventDefault|stopPropagation={() =>
								togglePin(getAccessToken(), item.type, item.id)}
							aria-label={$i18n.t('Unpin')}
						>
							<XMarkIcon className="size-3.5" strokeWidth="1.5" />
						</button>
					</Tooltip>
				</div>
			{/if}
		</div>
	{/each}
</div>
