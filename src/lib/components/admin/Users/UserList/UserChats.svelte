<script lang="ts">
	import { v4 as uuidv4 } from 'uuid';
	import { getAccessToken } from '$lib/stores/session';
	import { announce } from '$lib/utils/announce';
	import { getContext } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import { toast } from 'svelte-sonner';

	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	dayjs.extend(relativeTime);

	import { getChatListByUserId, deleteChatById } from '$lib/apis/chats';

	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Loader from '$lib/components/common/Loader.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import FilterMenu from '$lib/components/workspace/common/FilterMenu.svelte';
	import Trash from '$lib/components/icons/Trash.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';

	const i18n = getContext<Writable<i18nType>>('i18n');

	export let user;
	export let onSelect = () => {};

	let chatList: any[] | null = null;
	let page = 1;

	let query = '';
	let orderBy = 'updated_at';
	let direction = 'desc';
	let show = '';

	let filter = {};
	$: filter = {
		...(query ? { query } : {}),
		...(orderBy ? { order_by: orderBy } : {}),
		...(direction ? { direction } : {}),
		...(show ? { archived: show === 'archived' } : {})
	};

	$: if (filter !== null) {
		searchHandler();
	}

	let allChatsLoaded = false;
	let chatListLoading = false;

	let selectedChatId: string | null = null;
	let showDeleteConfirmDialog = false;

	let searchDebounceTimeout: ReturnType<typeof setTimeout>;

	const sortOrderId = `sort-order-${uuidv4()}`;

	const setSortKey = (key: string) => {
		if (orderBy === key) {
			direction = direction === 'asc' ? 'desc' : 'asc';
		} else {
			orderBy = key;
			direction = key === 'updated_at' ? 'desc' : 'asc';
		}
		announce(direction === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending'));
	};

	const searchHandler = async () => {
		clearTimeout(searchDebounceTimeout);

		page = 1;
		chatList = null;

		if (query === '') {
			chatList = await getChatListByUserId(getAccessToken(), user.id, page, filter);
			allChatsLoaded = (chatList ?? []).length === 0;
		} else {
			searchDebounceTimeout = setTimeout(async () => {
				chatList = await getChatListByUserId(getAccessToken(), user.id, page, filter);
				allChatsLoaded = (chatList ?? []).length === 0;
			}, 500);
		}
	};

	const loadMoreChats = async () => {
		chatListLoading = true;
		page += 1;

		const newChatList = await getChatListByUserId(getAccessToken(), user.id, page, filter);

		// once the bottom of the list has been reached (no results) there is no need to continue querying
		allChatsLoaded = newChatList.length === 0;

		if (newChatList.length > 0) {
			const existingIds = new Set((chatList ?? []).map((c) => c.id));
			chatList = [...(chatList ?? []), ...newChatList.filter((c: any) => !existingIds.has(c.id))];
		}

		chatListLoading = false;
	};

	const deleteHandler = async (chatId: string) => {
		const res = await deleteChatById(getAccessToken(), chatId).catch((error) => {
			toast.error(`${error}`);
		});

		if (res) {
			chatList = chatList?.filter((c) => c.id !== chatId) ?? null;
		}
	};
</script>

<ConfirmDialog
	bind:show={showDeleteConfirmDialog}
	on:confirm={() => {
		if (selectedChatId) {
			deleteHandler(selectedChatId);
			selectedChatId = null;
		}
	}}
/>

<!-- A column label that sorts, as in the group Users tab. -->
{#snippet sortLabel(key: string, label: string, className: string)}
	<button
		type="button"
		class="flex items-center gap-1 transition hover:text-base-600 dark:hover:text-base-400 {className}"
		on:click={() => setSortKey(key)}
		aria-describedby={orderBy === key ? sortOrderId : undefined}
	>
		<span class="truncate">{label}</span>
		{#if orderBy === key}
			{#if direction === 'asc'}<ChevronUp className="size-2.5 shrink-0" strokeWidth="2.5" />
			{:else}<ChevronDown className="size-2.5 shrink-0" strokeWidth="2.5" />{/if}
			<span id={sortOrderId} hidden
				>{direction === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending')}</span
			>
		{/if}
	</button>
{/snippet}

<!-- The group Users tab's toolbar, column labels and rows. -->
<div class="flex w-full flex-col">
	<div class="flex h-8 w-full shrink-0 items-center gap-2">
		<div class="flex min-w-0 flex-1 items-center">
			<div class="me-3 ms-1 self-center"><Search className="size-3.5" /></div>
			<div class="sr-only" aria-live="polite" aria-atomic="true">
				{#if query && chatList !== null}
					{chatList.length === 0
						? $i18n.t('No results found')
						: chatList.length === 1
							? $i18n.t('1 item')
							: $i18n.t('{{count}} items', { count: chatList.length })}
				{/if}
			</div>
			<input
				class="w-full rounded-e-xl bg-transparent py-1 text-sm outline-hidden"
				bind:value={query}
				aria-label={$i18n.t('Search Chats')}
				placeholder={$i18n.t('Search Chats')}
				maxlength="500"
			/>
		</div>

		<!-- The admin user list's FilterMenu: filters, then Sort. -->
		<div class="flex shrink-0 items-center gap-1">
			<FilterMenu
				sections={[
					{
						label: $i18n.t('Show'),
						value: show,
						items: [
							{ value: 'active', label: $i18n.t('Active') },
							{ value: 'archived', label: $i18n.t('Archived') }
						],
						onChange: (value: string) => {
							show = value;
						}
					},
					{
						label: $i18n.t('Sort'),
						value: orderBy === 'updated_at' ? '' : orderBy,
						items: [
							{ value: 'title', label: $i18n.t('Title') },
							{ value: 'created_at', label: $i18n.t('Created at') }
						],
						onChange: (value: string) => {
							orderBy = value || 'updated_at';
							direction = value === 'title' ? 'asc' : 'desc';
						}
					}
				]}
			/>
		</div>
	</div>

	{#if chatList === null}
		<div class="my-10 flex justify-center"><Spinner className="size-4" /></div>
	{:else if chatList.length > 0}
		<div
			class="flex w-full items-center gap-2 px-2 pt-1 pb-2 text-xs text-base-400 dark:text-base-600"
		>
			{@render sortLabel('title', $i18n.t('Title'), 'min-w-0 flex-1')}
			{@render sortLabel('updated_at', $i18n.t('Updated at'), 'w-24 shrink-0')}
			<div class="w-4 shrink-0"></div>
		</div>
		<ul class="flex flex-col" aria-label={$i18n.t('Chats')}>
			{#each chatList as chat (chat.id)}
				<li class="group flex min-h-7 w-full items-center gap-2 px-2 py-1">
					<a
						class="min-w-0 flex-1 truncate text-[0.8125rem] leading-5 text-base-800 transition-colors hover:text-base-1000 dark:text-base-200 dark:hover:text-base-0"
						href={`/s/${chat.id}`}
						on:click={() => onSelect()}>{chat.title}</a
					>
					<div class="w-24 shrink-0 truncate text-[0.6875rem] text-base-400 dark:text-base-500">
						<Tooltip
							content={new Date(chat.updated_at * 1000).toLocaleString($i18n.language, {
								dateStyle: 'medium',
								timeStyle: 'short'
							})}
						>
							{dayjs(chat.updated_at * 1000)
								.locale($i18n.language)
								.fromNow()}
						</Tooltip>
					</div>
					<!-- Shown on hover or focus, as the group Users tab's checkbox. -->
					<button
						type="button"
						class="flex w-4 shrink-0 text-base-400 opacity-0 transition hover:text-base-700 focus:opacity-100 group-hover:opacity-100 dark:text-base-500 dark:hover:text-base-200"
						aria-label={$i18n.t('Delete Chat')}
						title={$i18n.t('Delete Chat')}
						on:click={() => {
							selectedChatId = chat.id;
							showDeleteConfirmDialog = true;
						}}
					>
						<Trash className="size-3.5" />
					</button>
				</li>
			{/each}
		</ul>

		{#if !allChatsLoaded}
			<Loader
				on:visible={() => {
					if (!chatListLoading) loadMoreChats();
				}}
			>
				<div class="flex justify-center py-2"><Spinner className="size-3.5" /></div>
			</Loader>
		{/if}
	{:else}
		<div class="py-10 text-center text-xs text-base-500">
			{query ? $i18n.t('No results found') : $i18n.t('No chats found for this user.')}
		</div>
	{/if}
</div>
