<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, onMount } from 'svelte';

	import { socket } from '$lib/stores';
	import { getWaitingChats, type WaitingChat } from '$lib/apis/activity';
	import { formatElapsedShort } from '$lib/utils';
	import HomeTile from './HomeTile.svelte';

	export let rows: number;

	const i18n: typeof i18nType = getContext('i18n');
	let chats: WaitingChat[] | null = null;
	let more = false;

	const load = async (limit: number) => {
		const result = await getWaitingChats(getAccessToken(), limit).catch(() => null);
		chats = result?.items ?? [];
		more = result?.more ?? false;
	};
	$: load(rows);

	const onEvent = (event: { data?: { type?: string } }) => {
		if (event?.data?.type === 'chat:active') load(rows);
	};
	onMount(() => $socket?.on('events', onEvent));
	onDestroy(() => $socket?.off('events', onEvent));
</script>

<HomeTile
	title={$i18n.t('Waiting for you')}
	aside={chats?.length ? `${chats.length}${more ? '+' : ''}` : ''}
>
	{#each chats ?? [] as chat (chat.id)}
		<a href="/c/{chat.id}" class="flex h-[1.6875rem] items-center gap-2">
			<span class="size-1.5 shrink-0 rounded-full bg-yellow-500"></span>
			<span dir="auto" class="min-w-0 flex-1 truncate">{chat.title}</span>
			<span class="shrink-0 text-xs text-base-400 dark:text-base-500">
				{chat.question ? $i18n.t('Question') : $i18n.t('Approval')} · {formatElapsedShort(
					chat.updated_at
				)}
			</span>
		</a>
	{:else}
		{#if chats}
			<p class="text-base-400 dark:text-base-500">{$i18n.t('Nothing is waiting')}</p>
		{/if}
	{/each}
</HomeTile>
