<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	// @ts-ignore
	import fileSaver from 'file-saver';
	const { saveAs } = fileSaver;

	import dayjs from 'dayjs';
	import calendar from 'dayjs/plugin/calendar';
	import localizedFormat from 'dayjs/plugin/localizedFormat';
	import { withListFocus } from '$lib/utils/listFocus';
	import { getContext, onMount, onDestroy } from 'svelte';
	import type { Writable } from 'svelte/store';
	import { goto } from '$app/navigation';
	import { toast } from 'svelte-sonner';
	import { updateFolderChatLists } from '$lib/stores/folderStates';
	import { closeChatTabs } from '$lib/stores/chatViewStates';

	import {
		archiveChatById,
		deleteChatById,
		getAllArchivedChats,
		getArchivedChatCount,
		getArchivedChatList,
		unarchiveAllChats
	} from '$lib/apis/chats';
	import { chatId, settings, showSettings, user, visibleControls } from '$lib/stores';
	import { refreshSidebar, removeChats, setChatsArchived } from '$lib/stores/chatList';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Loader from '$lib/components/common/Loader.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';
	import Download from '$lib/components/icons/Download.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import Trash from '$lib/components/icons/Trash.svelte';
	import UndoAction from '$lib/components/icons/UndoAction.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	dayjs.extend(localizedFormat);
	dayjs.extend(calendar);

	const i18n: Writable<any> = getContext('i18n');

	let loading = false;
	let chatList: any[] | null = null;
	let chatCount: number | null = null;
	let page = 1;

	let query = '';
	let searchInput: HTMLInputElement;
	let chatListElement: HTMLDivElement;
	let orderBy = 'updated_at';
	let direction = 'desc';

	let allChatsLoaded = false;
	let chatListLoading = false;
	let searchDebounceTimeout: ReturnType<typeof setTimeout> | null = null;
	let searchController: AbortController;

	let selectedChatId: string | null = null;
	let showDeleteConfirmDialog = false;
	let showUnarchiveAllConfirmDialog = false;

	const getFilter = () => ({
		...(query ? { query } : {}),
		...(orderBy ? { order_by: orderBy } : {}),
		...(direction ? { direction } : {})
	});

	const loadChats = async () => {
		searchController?.abort();
		searchController = new AbortController();
		const { signal } = searchController;
		chatListLoading = false;
		page = 1;
		chatList = null;
		const res = await getArchivedChatList(getAccessToken(), page, getFilter(), signal);
		if (signal.aborted) return;
		chatList = res;
		allChatsLoaded = (chatList ?? []).length === 0;
		const count = await getArchivedChatCount(getAccessToken());
		if (!signal.aborted) chatCount = count;
	};

	const searchHandler = () => {
		searchController?.abort();
		chatList = null;
		if (searchDebounceTimeout) {
			clearTimeout(searchDebounceTimeout);
		}

		if (query === '') {
			loadChats();
		} else {
			searchDebounceTimeout = setTimeout(loadChats, 300);
		}
	};

	const loadMoreChats = async () => {
		if (chatListLoading || !chatList || allChatsLoaded || searchController.signal.aborted) return;
		const { signal } = searchController;
		chatListLoading = true;
		page += 1;

		const newChatList = await getArchivedChatList(getAccessToken(), page, getFilter(), signal);
		if (signal.aborted) return;
		allChatsLoaded = newChatList.length === 0;

		if (newChatList.length > 0) {
			chatList = [...(chatList || []), ...newChatList];
		}

		chatListLoading = false;
	};

	const setSortKey = async (key: string) => {
		if (orderBy === key) {
			direction = direction === 'asc' ? 'desc' : 'asc';
		} else {
			orderBy = key;
			direction = key === 'updated_at' ? 'desc' : 'asc';
		}

		await loadChats();
	};

	const exportChatsHandler = async () => {
		const chats = await getAllArchivedChats(getAccessToken());
		const blob = new Blob([JSON.stringify(chats)], {
			type: 'application/json'
		});
		saveAs(blob, `${$i18n.t('archived-chat-export')}-${Date.now()}.json`);
	};

	const unarchiveHandler = async (id: string) => {
		const restored = await archiveChatById(getAccessToken(), id).catch((error) => {
			toast.error(`${error}`);
		});
		if (!restored) return;
		updateFolderChatLists(restored, restored.folder_id);

		chatList = chatList?.filter((chat) => chat.id !== id) ?? null;
		if (chatCount !== null) chatCount -= 1;

		await setChatsArchived(getAccessToken(), [
			{ id, archived: !!restored.archived, pinned: !!restored.pinned }
		]);
	};

	const deleteHandler = async () => {
		if (!selectedChatId) return;

		const id = selectedChatId;
		const deleted = await deleteChatById(getAccessToken(), id).catch((error) => {
			toast.error(`${error}`);
		});
		if (!deleted) return;
		updateFolderChatLists({ id }, undefined, true);
		closeChatTabs(id);

		chatList = chatList?.filter((chat) => chat.id !== id) ?? null;
		if (chatCount !== null) chatCount -= 1;
		selectedChatId = null;

		if ($chatId === id) {
			await goto('/', { replaceState: true, state: { settings: true } });
			chatId.set('');
		}

		await removeChats(getAccessToken(), [id]);
	};

	const unarchiveAllHandler = async () => {
		loading = true;
		try {
			const success = await unarchiveAllChats(getAccessToken());
			if (!success) return;
			toast.success($i18n.t('All chats have been unarchived.'));
			await loadChats();
			await refreshSidebar(getAccessToken());
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			loading = false;
		}
	};

	onMount(loadChats);
	onDestroy(() => {
		searchController?.abort();
		if (searchDebounceTimeout) clearTimeout(searchDebounceTimeout);
	});
</script>

<ConfirmDialog
	bind:show={showDeleteConfirmDialog}
	on:confirm={() => {
		if (selectedChatId) withListFocus(chatListElement, selectedChatId, deleteHandler, searchInput);
	}}
/>

<ConfirmDialog
	bind:show={showUnarchiveAllConfirmDialog}
	message={$i18n.t('Are you sure you want to unarchive all archived chats?')}
	confirmLabel={$i18n.t('settings.personal.archivedChats.unarchiveAll.label')}
	on:confirm={() => {
		unarchiveAllHandler();
	}}
/>

<div bind:this={chatListElement} id="tab-archived-chats" class="flex flex-col h-full text-sm">
	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
		<div
			class="sticky top-0 z-10 flex shrink-0 items-center w-full gap-2 pb-2 bg-base-0 dark:bg-base-900"
		>
			<div class="flex min-w-0 flex-1 items-center gap-1.5">
				<Search className="size-3.5 shrink-0 text-base-400 dark:text-base-600" />
				<input
					bind:this={searchInput}
					data-settings-search
					class="min-w-0 flex-1 bg-transparent py-0.5 text-xs text-base-700 outline-hidden placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700"
					bind:value={query}
					on:input={searchHandler}
					aria-label={$i18n.t('Search Chats')}
					placeholder={$i18n.t('Search')}
					maxlength="500"
				/>
				{#if query}
					<div class="shrink-0">
						<button
							class="rounded-lg p-0.5 text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
							type="button"
							aria-label={$i18n.t('Clear search')}
							on:click={() => {
								query = '';
								searchHandler();
								searchInput?.focus();
							}}
						>
							<XMark className="size-3" strokeWidth="2" />
						</button>
					</div>
				{/if}
			</div>

			<Dropdown closeOnSelect align="end">
				<Tooltip content={$i18n.t('Actions')}>
					<button
						class="relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0"
						type="button"
						aria-label={$i18n.t('Actions')}
					>
						<EllipsisHorizontal className="size-3.5" />
					</button>
				</Tooltip>

				<div slot="content">
					<DropdownMenu className="min-w-[10.625rem] shadow-sm">
						{#if $visibleControls['chat.archive']}
							<button
								class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-lg bg-transparent px-2 text-xs hover:text-base-900 disabled:cursor-default disabled:opacity-30 dark:hover:text-base-100"
								disabled={loading || chatCount === 0}
								type="button"
								on:click={() => {
									showUnarchiveAllConfirmDialog = true;
								}}
							>
								{#if loading}
									<Spinner className="size-3.5 shrink-0" />
								{:else}
									<UndoAction className="size-3.5 shrink-0" strokeWidth="1.5" />
								{/if}
								<div class="min-w-0 flex-1 truncate text-start">
									{$i18n.t('settings.personal.archivedChats.unarchiveAll.label')}
								</div>
							</button>
						{/if}

						{#if $user?.role === 'admin' || ($user?.permissions?.chat?.export ?? true)}
							<button
								class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-lg bg-transparent px-2 text-xs hover:text-base-900 disabled:cursor-default disabled:opacity-30 dark:hover:text-base-100"
								disabled={loading || chatCount === 0}
								type="button"
								on:click={exportChatsHandler}
							>
								<Download className="size-3.5 shrink-0" strokeWidth="1.5" />
								<div class="min-w-0 flex-1 truncate text-start">
									{$i18n.t('settings.personal.archivedChats.exportArchivedChats.label')}
								</div>
							</button>
						{/if}
					</DropdownMenu>
				</div>
			</Dropdown>
		</div>

		<div class="sr-only" aria-live="polite" aria-atomic="true">
			{#if query && chatList !== null}
				{#if chatList.length === 0}
					{$i18n.t('No results found')}
				{:else if chatList.length === 1}
					{$i18n.t('1 item')}
				{:else}
					{$i18n.t('{{count}} items', { count: chatList.length })}
				{/if}
			{/if}
		</div>

		<div class="min-h-24">
			{#if chatList === null}
				<div class="flex min-h-20 items-center justify-center">
					<Spinner className="size-5" />
				</div>
			{:else if chatList.length === 0}
				<div
					class="flex min-h-20 items-center justify-center px-4 text-center text-xs text-base-500 dark:text-base-400"
				>
					{$i18n.t('You have no archived conversations.')}
				</div>
			{:else}
				<div role="table" aria-label={$i18n.t('settings.personal.archivedChats.title')}>
					<div class="flex items-center text-xs text-base-500 dark:text-base-400" role="row">
						<div
							class="flex flex-1"
							role="columnheader"
							aria-sort={orderBy === 'title'
								? direction === 'asc'
									? 'ascending'
									: 'descending'
								: undefined}
						>
							<button
								class="flex flex-1 items-center gap-1 py-0.5 text-start"
								type="button"
								on:click={() => setSortKey('title')}
							>
								{$i18n.t('Title')}
								{#if orderBy === 'title'}
									{#if direction === 'asc'}
										<ChevronUp className="size-2" />
									{:else}
										<ChevronDown className="size-2" />
									{/if}
								{/if}
							</button>
						</div>
						<div
							class="hidden w-24 sm:flex"
							role="columnheader"
							aria-sort={orderBy === 'updated_at'
								? direction === 'asc'
									? 'ascending'
									: 'descending'
								: undefined}
						>
							<button
								class="flex w-full items-center justify-end gap-1 py-0.5 text-end"
								type="button"
								on:click={() => setSortKey('updated_at')}
							>
								{$i18n.t('Updated at')}
								{#if orderBy === 'updated_at'}
									{#if direction === 'asc'}
										<ChevronUp className="size-2" />
									{:else}
										<ChevronDown className="size-2" />
									{/if}
								{/if}
							</button>
						</div>
						<div role="columnheader" aria-label={$i18n.t('Actions')}></div>
					</div>

					<div role="rowgroup">
						{#each chatList as chat (chat.id)}
							<div class="flex w-full justify-between gap-2 py-1 text-xs" role="row">
								<div class="me-auto min-w-0 max-w-xl flex-1 self-center" role="cell">
									<a
										class="block truncate text-base-800 hover:text-base-1000 dark:text-base-200 dark:hover:text-base-0"
										href={`/c/${chat.id}`}
										title={chat?.title}
										on:click={async (event) => {
											event.preventDefault();
											await goto(`/c/${chat.id}`);
											showSettings.set(false);
										}}
									>
										{chat?.title}
									</a>
								</div>
								<div
									class="hidden w-24 shrink-0 self-center justify-end text-base-500 dark:text-base-400 sm:flex"
									role="cell"
								>
									{$i18n.t(
										dayjs(chat?.updated_at * 1000)
											.locale($i18n.language)
											.calendar(null, {
												sameDay: '[Today]',
												nextDay: '[Tomorrow]',
												nextWeek: 'dddd',
												lastDay: '[Yesterday]',
												lastWeek: '[Last] dddd',
												sameElse: 'L'
											})
									)}
								</div>
								<div
									class="flex shrink-0 items-center justify-end text-base-500 dark:text-base-400"
									role="cell"
								>
									{#if $visibleControls['chat.archive']}
										<Tooltip content={$i18n.t('Unarchive Chat')}>
											<button
												class="rounded-lg {($settings?.highContrastMode ?? false)
													? 'p-[0.3125rem]'
													: 'p-1'} text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
												type="button"
												data-focus-row={chat.id}
												aria-label={$i18n.t('Unarchive Chat')}
												on:click={() => {
													withListFocus(chatListElement, chat.id, unarchiveHandler, searchInput);
												}}
											>
												<UndoAction className="size-3.5" strokeWidth="1.5" />
											</button>
										</Tooltip>
									{/if}
									{#if $user?.role === 'admin' || ($user?.permissions?.chat?.delete ?? true)}
										<Tooltip content={$i18n.t('Delete Chat')}>
											<button
												class="rounded-lg {($settings?.highContrastMode ?? false)
													? 'p-[0.3125rem]'
													: 'p-1'} text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
												type="button"
												data-focus-row={$visibleControls['chat.archive'] ? undefined : chat.id}
												aria-label={$i18n.t('Delete Chat')}
												on:click={() => {
													selectedChatId = chat.id;
													showDeleteConfirmDialog = true;
												}}
											>
												<Trash className="size-3.5" strokeWidth="1.5" />
											</button>
										</Tooltip>
									{/if}
								</div>
							</div>
						{/each}
					</div>
				</div>

				{#if !allChatsLoaded}
					<Loader
						on:visible={() => {
							if (!chatListLoading) {
								loadMoreChats();
							}
						}}
					>
						<div class="flex w-full items-center justify-center gap-2 py-1 text-xs animate-pulse">
							<Spinner className="size-4" />
							<div>{$i18n.t('Loading...')}</div>
						</div>
					</Loader>
				{/if}
			{/if}
		</div>
	</div>
</div>
