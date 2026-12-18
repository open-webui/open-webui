<script lang="ts">
	import { onMount, onDestroy } from 'svelte';
	import { goto, replaceState } from '$app/navigation';
	import { page } from '$app/stores';
	import { mobile, showTabs, showSidebar, socket, onSocketRestored, user } from '$lib/stores';
	import { commentLink } from '$lib/utils';
	import { refreshInboxCount, setInboxCount } from '$lib/stores/inbox';
	import { inboxRequest, type InboxItem } from '$lib/apis/notifications/inbox';
	import InboxPanel from './InboxPanel.svelte';
	import Comments from '$lib/components/comments/Comments.svelte';
	import type { CommentsRequest } from '$lib/components/comments/CommentsPanel.svelte';
	export let panel: InboxPanel | undefined = undefined;
	let comments: CommentsRequest | null = null;
	let alive = true;
	let timer: ReturnType<typeof setTimeout>;
	let connection: import('socket.io-client').Socket | null = null;
	const refresh = async () => {
		if (!alive) return;
		await refreshInboxCount();
		if (alive) panel?.refresh();
	};
	const changed = () => {
		clearTimeout(timer);
		timer = setTimeout(refresh, 150);
	};
	const eventHandler = (event: { data?: { type?: string } }) => {
		if (event?.data?.type === 'notifications:changed') changed();
	};
	$: if ($socket !== connection) {
		connection?.off('events', eventHandler);
		connection = $socket;
		connection?.on('events', eventHandler);
	}
	export const close = () => {
		if (!$page.state.inbox) return;
		replaceState('', { ...$page.state, inbox: false, inboxUserId: undefined });
	};
	export const select = async (item: InboxItem) => {
		const current = await inboxRequest<InboxItem>(`/${encodeURIComponent(item.id)}`, 'PATCH');
		if (!alive) return;
		if (!current.resource_type) return;
		const state = $mobile ? {} : { inbox: $page.state.inbox, inboxUserId: $page.state.inboxUserId };
		if ($mobile) {
			close();
			showSidebar.set(false);
		}
		if (
			current.object_type === 'comment' &&
			(current.resource_type === 'chat' || current.resource_type === 'canvas')
		) {
			await goto(
				commentLink({
					id: current.object_id!,
					resource_type: current.resource_type,
					resource_id: current.resource_id!,
					target_type: current.data.target_type ?? null,
					target_id: current.data.target_id ?? null
				}),
				{ state }
			);
			if (current.resource_type === 'chat')
				showTabs.set({ tab: 'comments', comment_id: current.object_id! });
		} else if (current.object_type === 'comment') {
			comments = {
				resource_type: current.resource_type as CommentsRequest['resource_type'],
				resource_id: current.resource_id!,
				comment_id: current.object_id!
			};
		} else if (current.object_type === 'chat_message' && current.resource_type === 'chat') {
			const query = new URLSearchParams({ message: current.data.message_id! });
			await goto(`/c/${encodeURIComponent(current.resource_id!)}?${query}`, { state });
		} else if (current.resource_type === 'channel') {
			const query = new URLSearchParams({
				message: current.object_id!,
				thread: current.data.parent_id ?? current.object_id!
			});
			await goto(`/channels/${encodeURIComponent(current.resource_id!)}?${query}`, { state });
		} else if (current.resource_type === 'automation')
			await goto(
				`/automations/${encodeURIComponent(current.resource_id!)}?run=${encodeURIComponent(current.object_id!)}`,
				{ state }
			);
		else if (current.resource_type === 'calendar')
			await goto(`/calendar?event=${encodeURIComponent(current.object_id!)}`, { state });
		else if (current.resource_type === 'task')
			await goto(`/tasks/${encodeURIComponent(current.resource_id!)}`, { state });
	};
	onMount(() => {
		if ($page.state.inbox && $page.state.inboxUserId !== $user?.id)
			replaceState('', { ...$page.state, inbox: false, inboxUserId: undefined });
		void refresh();
		return onSocketRestored(changed);
	});
	onDestroy(() => {
		alive = false;
		clearTimeout(timer);
		connection?.off('events', eventHandler);
		setInboxCount(0);
	});
</script>

<svelte:window on:focus={changed} />
<Comments modal bind:view={comments} />
