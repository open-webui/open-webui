<script lang="ts">
	import { v4 as uuidv4 } from 'uuid';
	import { getContext } from 'svelte';
	import dayjs from 'dayjs';
	import calendar from 'dayjs/plugin/calendar';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Loader from '$lib/components/common/Loader.svelte';
	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';

	dayjs.extend(calendar);

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	type SortKey = 'title' | 'updated_at' | 'user_name';

	export let chatList: Array<{
		id: string;
		title: string;
		updated_at: number;
		user_id?: string;
		user_name?: string;
		time_range?: string;
	}> | null = null;
	export let loading = false;
	export let allLoaded = false;
	export let showUserInfo = false;
	export let shareUrl = false;
	export let emptyMessage = 'No chats found';
	export let onLoadMore: (() => void) | null = null;
	export let onChatClick: ((chatId: string) => void) | null = null;
	export let orderBy: SortKey | null = null;
	export let direction: 'asc' | 'desc' = 'desc';
	export let onSort: ((key: SortKey) => void) | null = null;

	const sortOrderId = `sort-order-${uuidv4()}`;
</script>

<div>
	{#if chatList && chatList.length > 0}
		<div class="flex text-xs font-normal mb-1.5">
			<span id={sortOrderId} hidden
				>{direction === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending')}</span
			>
			{#if showUserInfo}
				{#if onSort}
					<button
						type="button"
						class="px-1.5 py-1 w-32 cursor-pointer select-none"
						on:click={() => onSort?.('user_name')}
						aria-describedby={orderBy === 'user_name' ? sortOrderId : undefined}
					>
						<div class="flex gap-1.5 items-center">
							{$i18n.t('User')}
							{#if orderBy === 'user_name'}
								<span class="font-normal">
									{#if direction === 'asc'}<ChevronUp className="size-2" />{:else}<ChevronDown
											className="size-2"
										/>{/if}
								</span>
							{:else}
								<span class="invisible"><ChevronUp className="size-2" /></span>
							{/if}
						</div>
					</button>
				{:else}
					<div class="px-1.5 py-1 w-32">
						{$i18n.t('User')}
					</div>
				{/if}
			{/if}
			{#if onSort}
				<button
					type="button"
					class="px-1.5 py-1 {showUserInfo
						? 'flex-1'
						: 'basis-3/5'} cursor-pointer select-none text-start"
					on:click={() => onSort?.('title')}
					aria-describedby={orderBy === 'title' ? sortOrderId : undefined}
				>
					<div class="flex gap-1.5 items-center">
						{$i18n.t('Title')}
						{#if orderBy === 'title'}
							<span class="font-normal">
								{#if direction === 'asc'}<ChevronUp className="size-2" />{:else}<ChevronDown
										className="size-2"
									/>{/if}
							</span>
						{:else}
							<span class="invisible"><ChevronUp className="size-2" /></span>
						{/if}
					</div>
				</button>
				<button
					type="button"
					class="px-1.5 py-1 hidden sm:flex {showUserInfo
						? 'w-28'
						: 'basis-2/5'} justify-end cursor-pointer select-none"
					on:click={() => onSort?.('updated_at')}
					aria-describedby={orderBy === 'updated_at' ? sortOrderId : undefined}
				>
					<div class="flex gap-1.5 items-center">
						{$i18n.t('Updated at')}
						{#if orderBy === 'updated_at'}
							<span class="font-normal">
								{#if direction === 'asc'}<ChevronUp className="size-2" />{:else}<ChevronDown
										className="size-2"
									/>{/if}
							</span>
						{:else}
							<span class="invisible"><ChevronUp className="size-2" /></span>
						{/if}
					</div>
				</button>
			{:else}
				<div class="px-1.5 py-1 {showUserInfo ? 'flex-1' : 'basis-3/5'}">
					{$i18n.t('Title')}
				</div>
				<div class="px-1.5 py-1 hidden sm:flex {showUserInfo ? 'w-28' : 'basis-2/5'} justify-end">
					{$i18n.t('Updated at')}
				</div>
			{/if}
		</div>
	{/if}
	<div class="max-h-[22rem] overflow-y-scroll">
		{#if loading && (!chatList || chatList.length === 0)}
			<div class="flex justify-center py-8">
				<Spinner />
			</div>
		{:else if !chatList || chatList.length === 0}
			<div class="text-center text-base-500 text-sm py-8">
				{$i18n.t(emptyMessage)}
			</div>
		{:else}
			{#each chatList as chat, idx (chat.id)}
				{#if chat.time_range && (idx === 0 || chat.time_range !== chatList[idx - 1]?.time_range)}
					<div
						class="w-full text-xs text-base-500 dark:text-base-500 font-normal {idx === 0
							? ''
							: 'pt-5'} pb-2 px-2"
					>
						{$i18n.t(chat.time_range)}
					</div>
				{/if}

				<div
					class="w-full flex items-center rounded-lg text-sm py-2 px-3 hover:bg-base-50 dark:hover:bg-base-850"
				>
					{#if showUserInfo && chat.user_id}
						<div class="w-32 shrink-0 flex items-center gap-2">
							<img
								src="{WEBUI_API_BASE_URL}/users/{chat.user_id}/profile/image"
								alt={chat.user_name || 'User'}
								class="size-5 rounded-full object-cover shrink-0"
							/>
							<span class="text-xs text-base-600 dark:text-base-400 truncate"
								>{chat.user_name || 'Unknown'}</span
							>
						</div>
					{/if}
					<a
						class={showUserInfo ? 'flex-1' : 'basis-3/5'}
						href={shareUrl ? `/s/${chat.id}` : `/c/${chat.id}`}
						on:click={() => onChatClick?.(chat.id)}
					>
						<div class="text-ellipsis line-clamp-1 w-full">
							{chat.title}
						</div>
					</a>

					<div class="{showUserInfo ? 'w-28' : 'basis-2/5'} flex items-center justify-end">
						<div class="hidden sm:flex text-base-500 dark:text-base-400 text-xs">
							{dayjs(chat.updated_at * 1000)
								.locale($i18n.language)
								.calendar(null, {
									sameDay: '[Today] h:mm A',
									lastDay: '[Yesterday] h:mm A',
									lastWeek: 'MMM D',
									sameElse: 'MMM D, YYYY'
								})}
						</div>
					</div>
				</div>
			{/each}

			{#if !allLoaded && onLoadMore}
				<Loader
					on:visible={() => {
						if (!loading) {
							onLoadMore();
						}
					}}
				>
					<div class="w-full flex justify-center py-1 text-xs animate-pulse items-center gap-2">
						<Spinner className="size-4" />
						<div>{$i18n.t('Loading...')}</div>
					</div>
				</Loader>
			{/if}
		{/if}
	</div>
</div>
