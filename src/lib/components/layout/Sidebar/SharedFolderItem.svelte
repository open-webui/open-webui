<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, createEventDispatcher, onMount } from 'svelte';
	import { registerFolderRefreshHandler } from '$lib/stores/chatList';
	import type { Writable } from 'svelte/store';

	const i18n: Writable<any> = getContext('i18n');
	const dispatch = createEventDispatcher();

	import { goto } from '$app/navigation';
	import { chatId, mobile, showSidebar } from '$lib/stores';
	import { getSharedFolderChats } from '$lib/apis/folders';

	import ChatItem from './ChatItem.svelte';
	import Collapsible from '../../common/Collapsible.svelte';
	import ChevronDown from './icons/ChevronDown.svelte';
	import ChevronRight from './icons/ChevronRight.svelte';
	import Eye from './icons/Eye.svelte';
	import FolderIcon from '$lib/components/icons/Folder.svelte';

	export let folder: any;
	export let allSharedFolders: any[] = [];
	export let className = '';

	const SIDEBAR_CHATS_PAGE_SIZE = 10;
	let expanded = false;
	let chats: any[] = [];
	let loading = false;
	let loaded = false;
	let page = 1;
	let hasMoreChats = false;

	onMount(() =>
		registerFolderRefreshHandler((folderId) => {
			if (loaded && (folderId === undefined || folderId === folder.id)) return loadChats();
		})
	);

	$: children = allSharedFolders.filter((f) => f.parent_id === folder.id);
	$: permission = folder.permission || 'read';
	$: isWritable = permission === 'write';

	const toggleExpand = async () => {
		expanded = !expanded;
		if (expanded && !loaded) {
			await loadChats();
		}
	};

	const loadChats = async (append = false) => {
		if (loading) {
			return;
		}

		loading = true;
		try {
			const nextPage = append ? page + 1 : 1;
			const res = await getSharedFolderChats(getAccessToken(), folder.id, {
				page: nextPage
			});
			if (res) {
				const nextChats = res.chats || [];
				chats = append ? [...chats, ...nextChats] : nextChats;
				page = nextPage;
				hasMoreChats = res.has_more ?? nextChats.length === SIDEBAR_CHATS_PAGE_SIZE;
			}
		} catch (e) {
			console.error('Failed to load shared folder chats', e);
			chats = [];
			hasMoreChats = false;
		} finally {
			loading = false;
			loaded = true;
		}
	};
</script>

<div class={className}>
	<!-- svelte-ignore a11y-no-static-element-interactions -->
	<div class="w-full group">
		<button
			class="w-full py-1 flex items-center gap-1 text-xs text-start font-normal
				text-base-600 dark:text-base-400
				hover:text-base-800 dark:hover:text-base-300
				transition-colors duration-100 cursor-pointer"
			on:click={toggleExpand}
		>
			<div class="shrink-0">
				{#if expanded}
					<ChevronDown className="size-3" strokeWidth="1.5" />
				{:else}
					<ChevronRight className="size-3" strokeWidth="1.5" />
				{/if}
			</div>

			<FolderIcon className="size-3.5 shrink-0" strokeWidth="2" />

			<div class="flex-1 truncate">
				{folder.name}
			</div>

			{#if folder.owner_name}
				<div class="shrink-0 text-[0.625rem] text-base-400 dark:text-base-600 pe-1">
					{folder.owner_name}
				</div>
			{/if}

			{#if !isWritable}
				<div
					class="shrink-0 text-[0.625rem] text-base-400 dark:text-base-600"
					title={$i18n.t('Read only')}
				>
					<Eye className="size-3" />
				</div>
			{/if}
		</button>
	</div>

	{#if expanded}
		<div class="ps-3">
			{#if loading && !loaded}
				<div class="flex gap-1 px-2 py-1.5" role="status" aria-label={$i18n.t('Loading')}>
					<span class="size-1 rounded-full bg-base-400 animate-pulse dark:bg-base-600"></span>
					<span
						class="size-1 rounded-full bg-base-400 animate-pulse [animation-delay:150ms] dark:bg-base-600"
					></span>
					<span
						class="size-1 rounded-full bg-base-400 animate-pulse [animation-delay:300ms] dark:bg-base-600"
					></span>
				</div>
			{:else}
				{#each chats as chat (chat.id)}
					<ChatItem
						id={chat.id}
						title={chat.title}
						createdAt={chat.created_at}
						updatedAt={chat.updated_at}
						lastReadAt={chat.last_read_at}
						active={chat.active ?? false}
						pendingApproval={chat.pending_approval ?? false}
						ownerName={chat.owner_name}
						participants={chat.participants ?? []}
						ownerUserId={chat.user_id}
						readonly={chat.readonly ?? !isWritable}
					/>
				{/each}

				{#each children as child (child.id)}
					<svelte:self folder={child} {allSharedFolders} />
				{/each}

				{#if hasMoreChats}
					<button
						class="w-full px-2 py-0.5 text-start text-[0.6875rem] text-base-400 transition hover:text-base-700 disabled:cursor-not-allowed dark:text-base-600 dark:hover:text-base-300"
						disabled={loading}
						on:click={() => loadChats(true)}
					>
						{#if loading}
							<div class="flex gap-1 px-2 py-1.5" role="status" aria-label={$i18n.t('Loading')}>
								<span class="size-1 rounded-full bg-base-400 animate-pulse dark:bg-base-600"></span>
								<span
									class="size-1 rounded-full bg-base-400 animate-pulse [animation-delay:150ms] dark:bg-base-600"
								></span>
								<span
									class="size-1 rounded-full bg-base-400 animate-pulse [animation-delay:300ms] dark:bg-base-600"
								></span>
							</div>
						{:else}
							{$i18n.t('Show more')}
						{/if}
					</button>
				{/if}

				{#if chats.length === 0 && children.length === 0 && !hasMoreChats}
					<div class="text-[0.6875rem] text-base-400 dark:text-base-600 py-1 px-2">
						{$i18n.t('Empty')}
					</div>
				{/if}
			{/if}
		</div>
	{/if}
</div>
