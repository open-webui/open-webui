<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { chatId, chatTitle } from '$lib/stores';
	import { updateChatById } from '$lib/apis/chats';
	import { refreshChatList, setChatTitle } from '$lib/stores/chatList';
	import type { AppLayoutContext } from '$lib/types';
	import { openFolderChat } from './folderChat';
	import type { Readable } from 'svelte/store';
	import {
		type CanEditChat,
		type FolderStatus,
		type FolderPriority,
		type WorkspaceChat,
		type WorkspacePage,
		isChatUnread
	} from '$lib/utils/folders';
	import ChatParticipants from '$lib/components/common/ChatParticipants.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import FolderTags from './FolderTags.svelte';
	import FolderChatMenu from './FolderChatMenu.svelte';
	import FolderChatLink from './FolderChatLink.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import FolderStatusControl from './FolderStatus.svelte';
	import FolderPriorityControl from './FolderPriority.svelte';
	import StatusIcon from './FolderStatusIcon.svelte';
	import PriorityIcon from './FolderPriorityIcon.svelte';
	import FolderStatusTime from './FolderStatusTime.svelte';
	import { formatDateDetails, formatShortDate } from '$lib/utils';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const canEdit = getContext<Readable<CanEditChat> | undefined>('folder-can-edit');

	export let groups: {
		id: string;
		label: string;
		status?: FolderStatus;
		priority?: FolderPriority;
		dot?: string;
		spinner?: boolean;
		page?: WorkspacePage;
	}[] = [];
	export let showPriority = true;
	export let saving = '';
	export let loading = false;
	export let loadingGroup = '';
	export let onMore: (id: string) => Promise<void>;
	export let onMove: (chat: WorkspaceChat, status: FolderStatus) => Promise<void>;
	export let onPriority: (chat: WorkspaceChat, priority: FolderPriority) => Promise<void>;
	export let onTagsChange: () => Promise<void>;
	export let collapsed: Record<string, boolean> = {};
	export let onCollapse: (id: string) => void;

	// Same payload as the sidebar chat item, so a row can be dropped into split view
	// or onto the composer.
	const chatDragStartHandler = (event: DragEvent, chat: WorkspaceChat) => {
		if (!event.dataTransfer) return;
		event.dataTransfer.setData('text/plain', JSON.stringify({ type: 'chat', id: chat.id }));
		event.dataTransfer.setData('application/x-open-webui-drag', '');
		event.dataTransfer.setData('application/x-open-webui-chat', chat.id);
	};

	let menuOpen: Record<string, boolean> = {};

	// Inline rename, like the sidebar chat item.
	let renaming = '';
	let renameValue = '';
	async function startRename(chat: WorkspaceChat) {
		renaming = chat.id;
		renameValue = chat.title;
		await tick();
		const input = container?.querySelector<HTMLInputElement>('[data-rename-input]');
		input?.focus();
		input?.select();
	}
	async function saveRename(chat: WorkspaceChat) {
		if (renaming !== chat.id) return;
		const title = renameValue.trim();
		renaming = '';
		if (!title || title === chat.title) return;
		try {
			await updateChatById(getAccessToken(), chat.id, { title });
			setChatTitle(chat.id, title);
			if (chat.id === $chatId) chatTitle.set(title);
			await Promise.all([
				refreshChatList(getAccessToken(), { refreshPinned: true }),
				onTagsChange()
			]);
		} catch (error) {
			toast.error(`${error}`);
		}
	}
	let container: HTMLDivElement;

	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');
	$: showStatusTime = groups.some((group) =>
		group.page?.chats.some((chat) => chat.status_since && chat.status)
	);

	function open(event: MouseEvent, chat: WorkspaceChat) {
		if ((event.target as Element).closest('a, button, input, [role="menu"]')) return;
		if (window.getSelection()?.toString()) return;
		openFolderChat(chat, appLayout, event);
	}

	// j/k and arrow keys move between rows, like Linear.
	function navigate(event: KeyboardEvent) {
		const keys: Record<string, number> = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 };
		const step = keys[event.key];
		if (!step || event.metaKey || event.ctrlKey || event.altKey) return;
		const target = event.target as HTMLElement;
		if (!target.matches('[data-row-link]')) return;
		const links = [...container.querySelectorAll<HTMLElement>('[data-row-link]')];
		const next = links[links.indexOf(target) + step];
		if (!next) return;
		event.preventDefault();
		next.focus();
		next.scrollIntoView({ block: 'nearest' });
	}

	// Ungrouped lists page in as the end of the list scrolls into view.
	function sentinel(node: HTMLElement, id: string) {
		let current = id;
		const observer = new IntersectionObserver(
			(entries) => {
				if (entries.some((entry) => entry.isIntersecting) && !loading && !loadingGroup)
					void onMore(current);
			},
			{ root: container, rootMargin: '240px' }
		);
		observer.observe(node);
		return {
			update(next: string) {
				current = next;
			},
			destroy() {
				observer.disconnect();
			}
		};
	}
</script>

<!-- svelte-ignore a11y-no-static-element-interactions -->
<div
	bind:this={container}
	class="folder-list scrollbar-hidden h-full min-h-0 min-w-0 overflow-y-auto px-3 @container"
	style="padding-bottom: calc(var(--folder-composer-space, 0px) + 1.5rem)"
	on:keydown={navigate}
>
	{#each groups as group (group.id)}
		{@const chats = group.page?.chats ?? []}
		{#if group.label}
			<!-- The header itself is frosted, so rows scrolling under it blur and a chat background image still shows around it. -->
			<!-- The whole header toggles the group, as a heading wrapping its button (the disclosure pattern). -->
			<h3 class="sticky top-0 z-[1] mt-1.5 first:mt-0">
				<button
					type="button"
					class="group-header group/header flex h-8 w-full items-center gap-2 rounded-xl ps-2 pe-3 text-start backdrop-blur-md"
					aria-expanded={!collapsed[group.id]}
					aria-label={collapsed[group.id]
						? $i18n.t('Expand {{name}}', { name: group.label })
						: $i18n.t('Collapse {{name}}', { name: group.label })}
					on:click={() => onCollapse(group.id)}
				>
					<span
						class="flex size-5 items-center justify-center text-base-400 transition-colors group-hover/header:text-base-700 dark:text-base-500 dark:group-hover/header:text-base-200"
					>
						<ChevronRight
							className="size-3 transition-transform {collapsed[group.id] ? '' : 'rotate-90'}"
							strokeWidth="2"
						/>
					</span>
					{#if group.status}
						<StatusIcon status={group.status} />
					{:else if group.priority}
						<PriorityIcon priority={group.priority} />
					{:else if group.spinner}
						<span class="flex size-3.5 shrink-0 items-center justify-center"
							><Spinner className="size-3" /></span
						>
					{:else if group.dot}
						<span class="flex size-3.5 shrink-0 items-center justify-center"
							><span class="size-2 rounded-full {group.dot}"></span></span
						>
					{/if}
					<span class="text-xs text-base-700 dark:text-base-200">
						{group.label}
					</span>
					<span class="text-xs tabular-nums text-base-400 dark:text-base-500"
						>{group.page?.total ?? ''}</span
					>
				</button>
			</h3>
		{/if}

		{#if !collapsed[group.id]}
			<ul class="py-0.5" aria-label={group.label || undefined}>
				{#each chats as chat (chat.id)}
					{@const unread = chat.id !== $chatId && !chat.active && isChatUnread(chat)}
					<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
					<li
						data-folder-item
						class="group flex cursor-pointer items-center gap-1.5 rounded-xl px-3 py-1.5 transition-colors hover:bg-base-50 focus-within:bg-base-50 dark:hover:bg-base-850/50 dark:focus-within:bg-base-850/50 {saving ===
						chat.id
							? 'opacity-60'
							: ''}"
						draggable={renaming !== chat.id}
						on:dragstart={(event) => chatDragStartHandler(event, chat)}
						on:click={(event) => open(event, chat)}
					>
						<!-- Status, its time, priority, then the marker dot a little apart. -->
						<div class="flex shrink-0 items-center gap-1">
							<div class="flex items-center gap-0.5">
								<FolderStatusControl {chat} disabled={!!saving || loading} onChange={onMove} />
								{#if showStatusTime}
									<!-- Time in status; fixed width keeps priorities and titles aligned across rows. -->
									<span class="flex w-6 shrink-0"><FolderStatusTime {chat} /></span>
								{/if}
								{#if showPriority}
									<FolderPriorityControl
										{chat}
										disabled={!!saving || loading}
										onChange={onPriority}
									/>
								{/if}
							</div>
							<!-- Same marker as the sidebar chat item; takes no space when absent. -->
							{#if chat.pending_approval || chat.active || unread}
								<span class="flex size-3 shrink-0 items-center justify-center">
									{#if chat.pending_approval}
										<span
											class="size-1.5 rounded-full bg-yellow-500"
											role="status"
											aria-label={$i18n.t('Waiting for approval')}
											title={$i18n.t('Waiting for approval')}
										></span>
									{:else if chat.active}
										<span role="status" aria-label={$i18n.t('Generating…')}
											><Spinner className="size-3" /></span
										>
									{:else if unread}
										<span
											class="size-1.5 rounded-full bg-sky-500"
											role="status"
											aria-label={$i18n.t('Unread')}
											title={$i18n.t('Unread')}
										></span>
									{/if}
								</span>
							{/if}
						</div>

						<div class="flex min-w-0 flex-1 items-center gap-2">
							{#if renaming === chat.id}
								<input
									data-rename-input
									class="min-w-0 flex-1 bg-transparent text-[0.8125rem] leading-5 text-base-900 outline-none dark:text-base-0"
									aria-label={$i18n.t('Rename')}
									bind:value={renameValue}
									on:blur={() => saveRename(chat)}
									on:keydown={(event) => {
										if (event.isComposing || event.keyCode === 229) return;
										if (event.key === 'Enter') {
											event.preventDefault();
											void saveRename(chat);
										} else if (event.key === 'Escape') {
											event.preventDefault();
											renaming = '';
										}
									}}
								/>
							{:else}
								<FolderChatLink
									rowLink
									chatId={chat.id}
									title={chat.title}
									disabled={!!menuOpen[chat.id]}
									className="min-w-0 shrink truncate rounded text-[0.8125rem] leading-5 outline-none focus-visible:underline {unread
										? 'text-base-900 dark:text-base-0'
										: 'text-base-700 dark:text-base-200'}"
									onclick={(event) => openFolderChat(chat, appLayout, event)}
								/>
							{/if}
							{#if chat.automation_id}
								<span
									class="flex shrink-0 text-base-400 dark:text-base-500"
									title={$i18n.t('Made by an automation')}
									role="img"
									aria-label={$i18n.t('Made by an automation')}
									><Icon name="clock" class="size-3" /></span
								>
							{/if}
							{#if chat.search_snippet}
								<span
									class="hidden min-w-0 flex-1 truncate text-xs text-base-400 @lg:block dark:text-base-500"
									>{chat.search_snippet}</span
								>
							{/if}
						</div>

						<div class="ms-2 flex shrink-0 items-center gap-3">
							<div class="hidden @md:flex">
								<FolderTags {chat} onChange={onTagsChange} />
							</div>
							<div class="hidden @sm:flex">
								<ChatParticipants
									participants={chat.participants ?? []}
									owner={{ id: chat.user_id, name: chat.owner_name ?? null }}
								/>
							</div>
							<!-- Created beside updated on wider lists, as task rows show them. -->
							<Tooltip
								as="span"
								className="hidden shrink-0 @lg:flex"
								placement="top-end"
								content={`${$i18n.t('Created')} · ${formatDateDetails(chat.created_at, $i18n.language)}`}
							>
								<time
									class="w-14 text-end text-[0.6875rem] tabular-nums text-base-400 dark:text-base-500"
									datetime={new Date(chat.created_at * 1000).toISOString()}
									>{formatShortDate(chat.created_at, $i18n.language)}</time
								>
							</Tooltip>
							<!-- The menu takes the date's place on hover, so nothing shifts. -->
							<div
								class="{$canEdit?.(chat)
									? 'date-slot'
									: ''} relative flex w-14 shrink-0 items-center justify-end"
								class:open={menuOpen[chat.id]}
							>
								<Tooltip
									as="span"
									className="row-date flex shrink-0"
									placement="top-end"
									content={`${$i18n.t('Updated')} · ${formatDateDetails(chat.updated_at, $i18n.language)}`}
								>
									<time
										class="w-14 text-end text-[0.6875rem] tabular-nums text-base-400 dark:text-base-500"
										datetime={new Date(chat.updated_at * 1000).toISOString()}
										>{formatShortDate(chat.updated_at, $i18n.language)}</time
									>
								</Tooltip>
								{#if $canEdit?.(chat)}
									<div class="chat-menu absolute inset-y-0 end-0 flex items-center">
										<FolderChatMenu
											{chat}
											bind:open={menuOpen[chat.id]}
											onRename={() => startRename(chat)}
											onChange={onTagsChange}
										/>
									</div>
								{/if}
							</div>
						</div>
					</li>
				{/each}
			</ul>

			{#if group.page?.has_more}
				{#if group.label}
					<button
						type="button"
						class="flex w-full items-center rounded-xl py-1.5 ps-9.5 text-xs text-base-400 transition-colors hover:bg-base-50 hover:text-base-700 disabled:pointer-events-none dark:text-base-500 dark:hover:bg-base-850/50 dark:hover:text-base-300"
						disabled={loading || !!loadingGroup}
						on:click={() => onMore(group.id)}
					>
						{loadingGroup === group.id
							? $i18n.t('Loading…')
							: $i18n.t('Show {{count}} more', {
									count: Math.max(0, (group.page?.total ?? 0) - chats.length)
								})}
					</button>
				{:else}
					<div use:sentinel={group.id} class="flex h-10 items-center justify-center">
						{#if loadingGroup === group.id}<Spinner className="size-3.5" />{/if}
					</div>
				{/if}
			{/if}
		{/if}
	{/each}
</div>

<style>
	/* A translucent tint, so the frosted header picks up the page background. */
	.group-header {
		background: color-mix(in oklab, var(--color-base-50) 80%, transparent);
	}
	:global(.dark) .group-header {
		background: color-mix(in oklab, var(--color-base-850) 60%, transparent);
	}

	/* The menu replaces the date on hover, focus, or while open; touch shows the menu. */
	@media (hover: hover) {
		.date-slot:not(.open) .chat-menu {
			opacity: 0;
			pointer-events: none;
		}
		:global([data-folder-item]:hover) .date-slot .chat-menu,
		:global([data-folder-item]:focus-within) .date-slot .chat-menu {
			opacity: 1;
			pointer-events: auto;
		}
		.date-slot.open :global(.row-date),
		:global([data-folder-item]:hover) .date-slot :global(.row-date),
		:global([data-folder-item]:focus-within) .date-slot :global(.row-date) {
			opacity: 0;
		}
	}
	@media (hover: none) {
		.date-slot :global(.row-date) {
			opacity: 0;
		}
	}
</style>
