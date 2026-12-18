<script lang="ts">
	import { getContext, onDestroy, onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { useNodes, useSvelteFlow } from '@xyflow/svelte';
	import { v4 as uuidv4 } from 'uuid';

	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { socket, user } from '$lib/stores';
	import { getPageContext } from '$lib/utils/page';
	import { focusIfLost } from '$lib/utils/listFocus';
	import {
		commentsRequest,
		getComments,
		resourceQuery,
		type CommentPosition,
		type CommentResource,
		type ResourceComment
	} from '$lib/apis/comments';

	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import CommentComposer from '$lib/components/comments/CommentComposer.svelte';
	import CommentItem from '$lib/components/comments/CommentItem.svelte';
	import CommentReplies from '$lib/components/comments/CommentReplies.svelte';
	import CommentReplyComposer from '$lib/components/comments/CommentReplyComposer.svelte';
	import type { CommentsRequest } from '$lib/components/comments/CommentsPanel.svelte';

	export let resource: CommentResource;
	// The board is loaded and has taken its first view, so a linked comment can move it.
	export let ready: boolean;
	// Above the drawing layer, so a click with the comment tool on a pin opens it.
	export let onTop: boolean;
	// The list of every comment, for a linked one that has no pin.
	export let list: CommentsRequest | null;

	// A comment on a node holds its spot as shares of the node's size, so it moves and resizes with it.
	type Pin = { target_id?: string | null; position: CommentPosition };

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const { url: pageUrl } = getPageContext();
	const flow = useSvelteFlow();
	const { viewport } = flow;
	const nodes = useNodes();

	const subscriptionId = uuidv4();
	let alive = true;
	let comments: ResourceComment[] = [];
	let openId: string | null = null;
	let createdId: string | null = null;
	let linkedReplyId: string | null = null;
	let draft: Pin | null = null;
	let revision = 0;
	let version = 0;
	let refreshTimer: ReturnType<typeof setTimeout>;

	let replyTo: ResourceComment | null = null;
	let postedComment: ResourceComment | null = null;
	let replyComposerVersion = 0;
	let composer: CommentComposer;

	let layer: HTMLDivElement;
	let card: HTMLDivElement | undefined;
	let area: HTMLDivElement;
	let areaWidth = 0;
	let areaHeight = 0;
	let cardWidth = 0;
	let cardHeight = 0;

	const pinOf = (comment: ResourceComment): Pin | null =>
		comment.meta?.position
			? { target_id: comment.target_id, position: comment.meta.position }
			: null;

	// Where a pin is on the canvas; nowhere once its node is gone.
	const locate = (pin: Pin | null): CommentPosition | null => {
		if (!pin?.target_id) return pin?.position ?? null;
		const node = flow.getInternalNode(pin.target_id);
		const { width, height } = node?.measured ?? {};
		if (!node || !width || !height) return null;
		const { x, y } = node.internals.positionAbsolute;
		return { x: x + pin.position.x * width, y: y + pin.position.y * height };
	};

	$: toScreen = ({ x, y }: CommentPosition) => ({
		x: x * $viewport.zoom + $viewport.x,
		y: y * $viewport.zoom + $viewport.y
	});
	let pins: { comment: ResourceComment; at: CommentPosition }[] = [];
	let draftAt: CommentPosition | null = null;
	$: {
		// Nodes move under their pins, so this runs again then.
		void $nodes;
		pins = comments.flatMap((comment) => {
			const at = locate(pinOf(comment));
			return at ? [{ comment, at }] : [];
		});
		draftAt = locate(draft);
	}
	// Apart from the pins, so a moving node doesn't load the open thread's replies again.
	$: thread = comments.find((comment) => comment.id === openId) ?? null;
	// The card hangs from its pin, and stays on the board at its edges.
	$: anchor = draftAt ?? pins.find(({ comment }) => comment.id === openId)?.at ?? null;
	$: cardAt = anchor && toScreen(anchor);
	const within = (value: number, size: number, available: number) =>
		Math.max(0, Math.min(value, available - size));

	const load = async () => {
		const current = ++version;
		try {
			const items: ResourceComment[] = [];
			let cursor: string | null = null;
			do {
				const page = await getComments(resource, cursor ?? undefined, true);
				if (!alive || current !== version) return;
				items.push(...page.items);
				cursor = page.next_cursor;
			} while (cursor);
			comments = items;
			revision += 1;
		} catch {
			// The pins already shown stay; the next change or reconnect loads them again.
		}
	};
	const refresh = () => {
		clearTimeout(refreshTimer);
		refreshTimer = setTimeout(load, 150);
	};

	const close = (restoreFocus = false) => {
		const pinId =
			restoreFocus &&
			(document.activeElement === document.body || card?.contains(document.activeElement))
				? (openId ?? createdId)
				: null;
		openId = null;
		createdId = null;
		linkedReplyId = null;
		replyTo = null;
		postedComment = null;
		draft = null;
		if (pinId) tick().then(() => focusIfLost(document.getElementById(`comment-pin-${pinId}`)));
	};

	// The list shows the same comments, so only one of them is open at a time.
	$: if (list) close();

	const openThread = (id: string) => {
		close();
		openId = id;
		tick().then(() => card?.focus());
	};

	// Opens a comment at its pin and brings it into view; false when it has none.
	export const show = (comment: ResourceComment): boolean => {
		const at = locate(pinOf(comment));
		if (!at) return false;
		if (!comments.some(({ id }) => id === comment.id)) comments = [...comments, comment];
		openThread(comment.id);
		flow.setCenter(at.x, at.y, { zoom: flow.getZoom(), duration: 200 });
		return true;
	};

	export const start = async (at: CommentPosition, nodeId: string | null) => {
		close();
		const node = nodeId ? flow.getInternalNode(nodeId) : null;
		const { width, height } = node?.measured ?? {};
		const origin = node?.internals.positionAbsolute;
		draft =
			origin && width && height
				? {
						target_id: nodeId,
						position: { x: (at.x - origin.x) / width, y: (at.y - origin.y) / height }
					}
				: { position: at };
		await tick();
		composer?.focus();
	};

	const submit = async (content: string, temp_id: string) => {
		if (!draft) return;
		const created = await commentsRequest<ResourceComment>('/', 'POST', {
			...resource,
			content,
			temp_id,
			position: draft.position,
			...(draft.target_id ? { target_type: 'canvas_node', target_id: draft.target_id } : {})
		});
		if (!alive) return;
		comments = [...comments.filter(({ id }) => id !== created.id), created];
		createdId = created.id;
	};

	const resetReply = () => {
		replyTo = null;
		replyComposerVersion += 1;
	};

	// A link to a comment opens its pin, or the list when it has none.
	let followed: string | null = null;
	$: linked = $pageUrl.searchParams.get('comment');
	$: if (ready && linked !== followed) {
		followed = linked;
		if (linked) follow(linked);
	}
	const follow = async (id: string) => {
		try {
			const comment = await commentsRequest<ResourceComment>(`/${encodeURIComponent(id)}`);
			const root = comment.parent_id
				? await commentsRequest<ResourceComment>(`/${comment.parent_id}`)
				: comment;
			if (!alive || followed !== id || resourceQuery(root) !== resourceQuery(resource)) return;
			if (!show(root)) list = { ...resource, comment_id: id };
			else if (root !== comment) linkedReplyId = id;
		} catch (e) {
			if (alive) toast.error(e instanceof Error ? e.message : String(e));
		}
	};

	const join = () =>
		$socket?.emit('comments:join', { ...resource, subscription_id: subscriptionId });
	const onConnect = () => {
		join();
		load();
	};
	const onEvent = (event: { data?: { type?: string; data?: CommentResource } }) => {
		const { type, data } = event?.data ?? {};
		if (type === 'comments:changed' && data && resourceQuery(data) === resourceQuery(resource))
			refresh();
	};

	onMount(() => {
		const connection = $socket;
		connection?.on('connect', onConnect);
		connection?.on('events', onEvent);
		window.addEventListener('comments:updated', refresh);
		onConnect();
		return () => {
			window.removeEventListener('comments:updated', refresh);
			connection?.emit('comments:leave', { subscription_id: subscriptionId });
			connection?.off('connect', onConnect);
			connection?.off('events', onEvent);
		};
	});
	onDestroy(() => {
		alive = false;
		clearTimeout(refreshTimer);
	});
</script>

<!-- Menus the card opens sit outside the board, so only a press on the board closes it. -->
<svelte:window
	on:pointerdown={(event) => {
		if (!(event.target instanceof Element) || card?.contains(event.target)) return;
		if (event.target.closest('.canvas-board') === layer.closest('.canvas-board')) close();
	}}
	on:keydown={(event) => {
		if (event.isComposing || event.keyCode === 229) return;
		if (event.key === 'Escape' && !document.getElementById('suggestions-container')) close(true);
	}}
/>

{#snippet pin(at: CommentPosition, person: { id?: string; name?: string } | null, id: string)}
	{@const { x, y } = toScreen(at)}
	<!-- Its bottom-left corner points at the spot. -->
	<button
		id={id ? `comment-pin-${id}` : undefined}
		type="button"
		class="pointer-events-auto absolute top-0 left-0 rounded-full rounded-bl-none border bg-base-0 p-0.5 shadow-sm transition-colors dark:bg-base-900 {id ===
		openId
			? 'border-base-400 dark:border-base-500'
			: 'border-base-200 hover:border-base-400 dark:border-base-700 dark:hover:border-base-500'}"
		style="transform: translate({x}px, {y}px) translateY(-100%);"
		aria-label="{$i18n.t('Comment')}: {person?.name ?? $i18n.t('Unknown User')}"
		aria-expanded={id === openId}
		on:click={() => id && openThread(id)}
	>
		<ProfileImage
			src={person?.id ? `${WEBUI_API_BASE_URL}/users/${person.id}/profile/image` : undefined}
			className="size-5 shrink-0 rounded-full!"
		/>
	</button>
{/snippet}

<div
	bind:this={layer}
	class="canvas-comments pointer-events-none absolute inset-0 overflow-clip {onTop
		? 'z-[5]'
		: 'z-[4]'}"
>
	{#each pins as { comment, at } (comment.id)}
		{@render pin(at, comment.user, comment.id)}
	{/each}
	{#if draftAt}
		{@render pin(draftAt, $user ?? null, '')}
	{/if}

	<!-- Clear of the buttons at the board's top and the toolbar at its bottom. -->
	<div
		bind:this={area}
		bind:clientWidth={areaWidth}
		bind:clientHeight={areaHeight}
		class="absolute inset-x-0 top-10 bottom-14"
	>
		{#if cardAt}
			<div
				bind:clientWidth={cardWidth}
				bind:clientHeight={cardHeight}
				class="absolute top-0 left-0 flex max-h-full w-88 max-w-full p-2"
				style="transform: translate({within(cardAt.x, cardWidth, areaWidth)}px, {within(
					cardAt.y - area.offsetTop,
					cardHeight,
					areaHeight
				)}px);"
			>
				<div
					bind:this={card}
					role="dialog"
					aria-label={$i18n.t('Comments')}
					tabindex="-1"
					class="pointer-events-auto max-h-96 min-w-0 flex-1 cursor-auto overflow-y-auto rounded-2xl border border-base-100/50 bg-base-0 shadow-lg dark:border-base-800/50 dark:bg-base-900"
				>
					{#if draftAt}
						<div class="p-2">
							<CommentComposer
								bind:this={composer}
								{resource}
								draftKey={`${$user?.id}:${resourceQuery(resource)}:pin`}
								onSubmit={submit}
								onSubmitted={() => close(true)}
							/>
						</div>
					{:else if thread}
						{#key thread.id}
							<CommentItem
								comment={thread}
								onLocate={null}
								onReply={(comment) => {
									resetReply();
									replyTo = comment;
								}}
								onChange={load}
							/>
							<CommentReplies
								parent={thread}
								{revision}
								replyTo={replyTo?.id === openId ? null : replyTo}
								{postedComment}
								linkedCommentId={linkedReplyId}
								onCancel={() => (replyTo = null)}
								onSubmitted={() => (replyTo = null)}
								onPosted={(comment) => (postedComment = comment)}
								onReply={(comment) => (replyTo = comment)}
								onChange={load}
								onError={(e) => toast.error(e instanceof Error ? e.message : String(e))}
							/>
							{#if !replyTo || replyTo.id === openId}
								{#key replyComposerVersion}
									<CommentReplyComposer
										comment={thread}
										className="p-2"
										compact
										autofocus={!!replyTo}
										onCancel={null}
										onSubmitted={resetReply}
										onPosted={(comment) => (postedComment = comment)}
									/>
								{/key}
							{/if}
						{/key}
					{/if}
				</div>
			</div>
		{/if}
	</div>
</div>
