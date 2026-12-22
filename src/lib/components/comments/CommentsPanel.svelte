<script context="module" lang="ts">
	import type { CommentResource, CommentTarget } from '$lib/apis/comments';
	export type CommentsRequest = CommentResource & CommentTarget & { comment_id?: string };
</script>

<script lang="ts">
	import { getContext, onMount, onDestroy, tick } from 'svelte';
	import { socket, user } from '$lib/stores';
	import {
		commentsRequest,
		getComments,
		resourceQuery,
		CommentError,
		type ResourceComment
	} from '$lib/apis/comments';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import CommentItem from './CommentItem.svelte';
	import CommentReplies from './CommentReplies.svelte';
	import CommentComposer from './CommentComposer.svelte';
	import CommentReplyComposer from './CommentReplyComposer.svelte';
	import { scrollToComment } from '$lib/utils';
	import { v4 as uuidv4 } from 'uuid';
	export let view: CommentsRequest;
	export let embedded = false;
	// Inline in a page's flow: the page gives the padding and the scrolling.
	export let inline = false;
	export let modal = false;
	export let onClose: () => void = () => {};
	export let onLocate: ((comment: ResourceComment) => boolean) | undefined = undefined;
	export let onCountChange: (count: number) => void = () => {};
	let total: number | null = null;
	const i18n = getContext<any>('i18n');
	// Dynamic keys for i18next-parser.
	// $i18n.t('Comment on this page')
	// $i18n.t('Comment on this message')
	// $i18n.t('Skill')
	// $i18n.t('Tool')
	const resourceLabels = {
		model: 'Model',
		knowledge: 'Knowledge',
		prompt: 'Prompt',
		skill: 'Skill',
		tool: 'Tool',
		note: 'Note',
		chat: 'Chat',
		// $i18n.t('Task')
		task: 'Task',
		canvas: 'Canvas'
	};
	let resource: CommentResource | null = null;
	const subscriptionId = uuidv4();
	let title = '';
	$: if (resource && total !== null) window.dispatchEvent(new Event('comments:updated'));
	let composerVersion = 0;
	let composer: CommentComposer;
	let loadedCount = 0;
	let items: ResourceComment[] = [];
	let cursor: string | null = null;
	let replyTo: ResourceComment | null = null;
	let postedComment: ResourceComment | null = null;
	let linkedRootId: string | null = null;
	let linkedCommentId: string | null = null;
	let commentList: HTMLDivElement;
	let revealPending = false;
	let error = '';
	let loading = true;
	let alive = true;
	let loadingMore = false;
	let refreshTimer: ReturnType<typeof setTimeout>;
	let connection: import('socket.io-client').Socket | null = null;
	let refreshVersion = 0;
	let revision = 0;
	// Deleted comments stay as tombstones only while they still anchor live replies.
	$: visibleItems = items.filter((comment) => !comment.deleted_at || comment.reply_count > 0);
	let previousView = view;
	$: if (view !== previousView) {
		previousView = view;
		replyTo = null;
	}
	const clearContext = () => {
		replyTo = null;
		view = { ...view, target_id: undefined, target_type: undefined, anchor: undefined };
	};
	const reply = (comment: ResourceComment) => {
		replyTo = comment;
	};
	const postedReply = (comment: ResourceComment) => {
		if (!alive) return;
		postedComment = comment;
		linkedRootId = comment.parent_id;
		linkedCommentId = comment.id;
		void refresh();
	};
	const fail = (e: unknown) => {
		if (!alive) return;
		error = e instanceof Error ? e.message : String(e);
		if (e instanceof CommentError && [401, 403, 404].includes(e.status)) {
			items = [];
			replyTo = null;
			resource = null;
		}
	};
	const refresh = async () => {
		if (!resource || !alive) return;
		const version = ++refreshVersion;
		try {
			const result = await getComments(resource);
			while (alive && result.next_cursor && result.items.length < loadedCount) {
				const next = await getComments(resource, result.next_cursor);
				result.items.push(...next.items);
				result.next_cursor = next.next_cursor;
			}
			if (!alive || version !== refreshVersion) return;
			loadedCount = result.items.length;
			if (linkedRootId && !result.items.some((c) => c.id === linkedRootId))
				result.items.push(await commentsRequest<ResourceComment>(`/${linkedRootId}`));
			if (!alive || version !== refreshVersion) return;
			items = result.items.sort((a, b) => a.created_at - b.created_at || a.id.localeCompare(b.id));
			cursor = result.next_cursor;
			total = result.total;
			onCountChange(total);
			revision += 1;
			error = '';
		} catch (e) {
			if (version === refreshVersion) fail(e);
		}
	};
	const join = () => {
		if (resource)
			connection?.emit(
				'comments:join',
				{ ...resource, subscription_id: subscriptionId },
				(result: { error?: string }) => {
					if (result?.error) fail(new CommentError(403, result.error));
				}
			);
	};
	const changed = (event: { data?: { type?: string; data?: CommentResource } }) => {
		const { type, data } = event?.data ?? {};
		if (!data) return;
		if (
			data.resource_type !== resource?.resource_type ||
			data.resource_id !== resource?.resource_id
		)
			return;
		if (type === 'comments:unavailable') {
			fail(new CommentError(403, $i18n.t('Comments are no longer available.')));
			return;
		}
		if (type !== 'comments:changed') return;
		clearTimeout(refreshTimer);
		refreshTimer = setTimeout(refresh, 150);
	};
	const reconnect = () => {
		join();
		refresh();
	};
	const revealInitialPosition = () => {
		if (!alive || loading || !revealPending || !commentList) return;
		if (commentList.querySelector('[aria-busy="true"]')) return;
		revealPending = false;
		if (linkedCommentId) scrollToComment(linkedCommentId);
		else commentList.scrollTop = commentList.scrollHeight;
	};
	const setup = async () => {
		loading = true;
		revealPending = true;
		try {
			const context = await commentsRequest<CommentResource & { title: string }>(
				`/context?${resourceQuery(view)}`
			);
			if (!alive) return;
			resource = { resource_type: context.resource_type, resource_id: context.resource_id };
			title = context.title;
			if (view.comment_id) {
				const comment = await commentsRequest<ResourceComment>(`/${view.comment_id}`);
				if (!alive) return;
				if (
					comment.resource_type !== resource.resource_type ||
					comment.resource_id !== resource.resource_id
				)
					throw new CommentError(404, 'Comment not found');
				linkedRootId = comment.parent_id ?? comment.id;
				linkedCommentId = comment.id;
			}
			await refresh();
			join();
		} catch (e) {
			fail(e);
		} finally {
			if (alive) loading = false;
		}
		await tick();
		revealInitialPosition();
	};
	const more = async () => {
		if (!resource || loadingMore) return;
		loadingMore = true;
		const version = ++refreshVersion;
		try {
			const result = await getComments(resource, cursor ?? undefined);
			if (!alive || version !== refreshVersion) return;
			loadedCount += result.items.length;
			items = [...items, ...result.items.filter((c) => !items.some((old) => old.id === c.id))].sort(
				(a, b) => a.created_at - b.created_at || a.id.localeCompare(b.id)
			);
			cursor = result.next_cursor;
			total = result.total;
			onCountChange(total);
		} catch (e) {
			if (version === refreshVersion) fail(e);
		} finally {
			loadingMore = false;
		}
	};
	onMount(() => {
		setup();
	});
	$: if ($socket !== connection) {
		connection?.emit('comments:leave', { subscription_id: subscriptionId });
		connection?.off('events', changed);
		connection?.off('connect', reconnect);
		connection = $socket;
		connection?.on('events', changed);
		connection?.on('connect', reconnect);
		join();
	}
	onDestroy(() => {
		alive = false;
		clearTimeout(refreshTimer);
		connection?.emit('comments:leave', { subscription_id: subscriptionId });
		connection?.off('events', changed);
		connection?.off('connect', reconnect);
	});
</script>

<svelte:window on:focus={refresh} />
<div
	class="flex flex-col w-full {inline ? '' : 'min-h-0 h-full'} {embedded
		? ''
		: 'bg-base-0 dark:bg-base-900'}"
>
	<div class="sr-only" aria-live="polite" aria-atomic="true">{loading ? '' : error}</div>

	{#if !embedded}
		<header class="sticky top-0 flex min-h-10 shrink-0 items-center justify-between px-4 py-1.5">
			<h2 class="flex items-center gap-1 font-normal text-sm" {title}>
				{$i18n.t('Comments')}{#if total !== null && total > 0}<span
						class="text-[0.8125rem] leading-none text-base-400/70 dark:text-base-500/70 font-normal"
						>{total}</span
					>{/if}
			</h2>
			<Tooltip content={$i18n.t('Close')}>
				<button
					type="button"
					aria-label={$i18n.t('Close')}
					class="flex h-7 items-center justify-center rounded-lg text-base-500 hover:text-base-700 dark:text-base-400 dark:hover:text-base-300 px-0"
					on:click={onClose}><XMark className="size-4" /></button
				>
			</Tooltip>
		</header>
	{/if}
	{#if modal && resource && title}
		<div class="flex min-w-0 shrink-0 items-baseline gap-1.5 px-4 pb-1 leading-4">
			<span class="shrink-0 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t(resourceLabels[resource.resource_type])}
			</span>
			<span class="truncate text-xs font-normal" {title}>{title}</span>
		</div>
	{/if}
	<div
		bind:this={commentList}
		class="w-full {inline ? '' : 'flex-1 min-h-0 overflow-y-auto will-change-transform'}"
		class:flex={!items.length}
		class:flex-col={!items.length}
	>
		{#if loading}<div class="flex items-center justify-center py-5" class:flex-1={!items.length}>
				<Spinner className="size-5" />
			</div>{/if}
		{#if error && !loading}<div
				class={items.length
					? 'px-4 py-2'
					: 'flex flex-1 flex-col items-center justify-center px-4 py-6 text-center'}
			>
				<p class="text-xs text-base-500 dark:text-base-400">{error}</p>
				<button
					type="button"
					class="mt-1 text-xs text-base-500 hover:text-base-700 dark:hover:text-base-300"
					on:click={setup}>{$i18n.t('Retry')}</button
				>
			</div>{/if}
		{#if resource && !loading}
			{#if !visibleItems.length && !error && !inline}<div
					class="flex flex-1 items-center justify-center px-4 py-6 text-center text-xs text-base-500"
				>
					{$i18n.t('No comments yet')}
				</div>{/if}
			{#each visibleItems as comment (comment.id)}
				<!-- Inline in a page, comments line up with the text around them. -->
				<div class="{inline ? '-mx-0.5' : 'mx-1.5'} my-0.5">
					<CommentItem {comment} onReply={reply} onChange={refresh} {onLocate} />

					{#if replyTo?.id === comment.id}
						<div class="ms-4">
							{#key replyTo.id}<CommentReplyComposer
									comment={replyTo}
									onCancel={() => (replyTo = null)}
									onSubmitted={(id) => {
										if (replyTo?.id === id) replyTo = null;
									}}
									onPosted={postedReply}
								/>{/key}
						</div>
					{/if}
					<CommentReplies
						parent={comment}
						{revision}
						{replyTo}
						{postedComment}
						onCancel={() => (replyTo = null)}
						onSubmitted={(id) => {
							if (replyTo?.id === id) replyTo = null;
						}}
						onPosted={postedReply}
						linkedCommentId={linkedRootId === comment.id && linkedCommentId !== comment.id
							? linkedCommentId
							: null}
						onReply={reply}
						onChange={refresh}
						onError={fail}
						onLoaded={revealInitialPosition}
					/>
				</div>
			{/each}
			{#if cursor}<button
					type="button"
					class="mx-4 my-3 text-xs text-base-500 hover:text-base-700 dark:hover:text-base-300"
					disabled={loadingMore}
					on:click={more}>{$i18n.t('Load more')}</button
				>{/if}
		{/if}
	</div>
	{#if resource && !loading}
		<!-- Inline in a page, the input comes first and lines up with the page's content. -->
		<div class="shrink-0 {inline ? 'order-first pb-2' : 'px-3 pt-1 pb-3 mt-2'}">
			{#key `${resourceQuery(resource)}:${composerVersion}`}
				<CommentComposer
					bind:this={composer}
					onSubmitted={async () => {
						composerVersion++;
						await tick();
						if (alive) composer?.focus();
						if (alive && linkedCommentId)
							document
								.getElementById(`comment-${linkedCommentId}`)
								?.scrollIntoView({ block: 'nearest' });
					}}
					{resource}
					draftKey={`${$user?.id}:${resourceQuery(resource)}:root`}
					contextLabel={view.target_id
						? $i18n.t(
								view.target_type === 'note_page'
									? 'Comment on this page'
									: 'Comment on this message'
							)
						: ''}
					quote={view.anchor?.quote ?? ''}
					onClearContext={clearContext}
					onSubmit={async (content, temp_id) => {
						const created = await commentsRequest<ResourceComment>('/', 'POST', {
							...resource,
							content,
							temp_id,
							target_type: view.target_type,
							target_id: view.target_id,
							anchor: view.anchor
						});
						if (!alive) return;
						linkedRootId = created.id;
						linkedCommentId = created.id;
						clearContext();
						await refresh();
					}}
				/>
			{/key}
		</div>
	{/if}
</div>
