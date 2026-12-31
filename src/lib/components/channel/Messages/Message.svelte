<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	// Keep keys in nested template expressions visible to i18next-parser.
	// $i18n.t("and");
	// $i18n.t("and {{COUNT}} others");

	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	import isToday from 'dayjs/plugin/isToday';
	import isYesterday from 'dayjs/plugin/isYesterday';
	import localizedFormat from 'dayjs/plugin/localizedFormat';

	dayjs.extend(relativeTime);
	dayjs.extend(isToday);
	dayjs.extend(isYesterday);
	dayjs.extend(localizedFormat);

	import { getContext, tick } from 'svelte';
	const i18n = getContext<Writable<i18nType>>('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

	import { formatDate } from '$lib/utils';
	import type { AppLayoutContext } from '$lib/types';

	import { settings, user, shortCodesToEmojis, models } from '$lib/stores';
	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { getMessageData } from '$lib/apis/channels';

	import AppChannelReply from '../AppChannelReply.svelte';
	import { getAppMessageText } from '$lib/utils/apps';
	import Markdown from '$lib/components/chat/Messages/Markdown.svelte';
	import StructuredOutputRenderer from '$lib/components/chat/Messages/StructuredOutputRenderer.svelte';
	import { buildOutputDisplayItems } from '$lib/components/chat/Messages/structuredOutput';
	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import Grid from '$lib/components/icons/Grid.svelte';
	import Pencil from '$lib/components/icons/Pencil.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import Image from '$lib/components/common/Image.svelte';
	import FileItem from '$lib/components/common/FileItem.svelte';
	import ProfilePreview from './Message/ProfilePreview.svelte';
	import ChatBubbleOvalEllipsis from '$lib/components/icons/ChatBubble.svelte';
	import FaceSmile from '$lib/components/icons/FaceSmile.svelte';
	import EmojiPicker from '$lib/components/common/EmojiPicker.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import Emoji from '$lib/components/common/Emoji.svelte';
	import Skeleton from '$lib/components/chat/Messages/Skeleton.svelte';
	import ArrowUpLeftAlt from '$lib/components/icons/ArrowUpLeftAlt.svelte';
	import PinSlash from '$lib/components/icons/PinSlash.svelte';
	import Pin from '$lib/components/icons/Pin.svelte';

	export let className = '';

	export let message;
	export let channel;

	export let showUserProfile = true;
	export let thread = false;
	export let id: string | null = null;

	export let replyToMessage = false;
	export let disabled = false;
	export let pending = false;

	export let onDelete: Function = () => {};
	export let onEdit: Function = () => {};
	export let onReply: Function = () => {};
	export let onPin: Function = () => {};
	export let onThread: Function = () => {};
	export let onReaction: Function = () => {};

	let showButtons = false;

	const trackActions = (node: HTMLElement, keepOpen: boolean) => {
		const anchor = node.parentElement!;
		const messageElement = anchor.parentElement!;
		let destroyed = false;

		const update = () => {
			if (destroyed) return;
			const visible =
				!showDeleteConfirmDialog &&
				(keepOpen ||
					[messageElement, node].some(
						(element) => element.matches(':hover') || element.contains(document.activeElement)
					));
			node.style.opacity = visible ? '1' : '0';
			node.style.pointerEvents = visible ? 'auto' : 'none';
		};
		const scheduleUpdate = () => requestAnimationFrame(update);
		const events = ['pointerenter', 'pointerleave', 'focusin', 'focusout'];
		for (const element of [messageElement, node]) {
			for (const event of events) element.addEventListener(event, scheduleUpdate);
		}
		update();
		return {
			update(value: boolean) {
				keepOpen = value;
				update();
			},
			destroy() {
				destroyed = true;
				for (const element of [messageElement, node]) {
					for (const event of events) element.removeEventListener(event, scheduleUpdate);
				}
			}
		};
	};

	let edit = false;
	let editButtonElement: HTMLButtonElement;
	let editedContent = null;

	const editMessageConfirmHandler = () => {
		onEdit(editedContent);
		edit = false;
		editedContent = null;
	};

	const cancelEditMessage = async () => {
		edit = false;
		editedContent = null;
		await tick();
		editButtonElement?.focus();
	};

	let showDeleteConfirmDialog = false;
	$: renderedMessageId = message ? (id ? `${id}-${message.id}` : message.id) : null;
	$: contentId = message?.client_id
		? id
			? `${id}-${message.client_id}`
			: message.client_id
		: renderedMessageId;
	$: replyToMessageId = message?.reply_to_message
		? id
			? `${id}-${message.reply_to_message.id}`
			: message.reply_to_message.id
		: null;

	// Swipe-to-reply state
	let swipeStartX = 0;
	let swipeStartY = 0;
	let swipeOffsetX = 0;
	let isSwiping = false;
	let swipeLocked = false; // locked to horizontal once determined
	let swipeMessageEl: HTMLElement | null = null;

	const SWIPE_THRESHOLD = 60;
	const SWIPE_MAX = 100;
	const SWIPE_DEAD_ZONE = 10;

	const handleTouchStart = (e: TouchEvent) => {
		if (disabled || edit || !onReply) return;
		const touch = e.touches[0];
		swipeStartX = touch.clientX;
		swipeStartY = touch.clientY;
		swipeOffsetX = 0;
		isSwiping = false;
		swipeLocked = false;
	};

	const handleTouchMove = (e: TouchEvent) => {
		if (disabled || edit || !onReply) return;
		const touch = e.touches[0];
		const deltaX = touch.clientX - swipeStartX;
		const deltaY = touch.clientY - swipeStartY;

		// Determine swipe direction from dead zone
		if (
			!swipeLocked &&
			(Math.abs(deltaX) > SWIPE_DEAD_ZONE || Math.abs(deltaY) > SWIPE_DEAD_ZONE)
		) {
			if (Math.abs(deltaY) > Math.abs(deltaX)) {
				// Vertical scroll — abort swipe tracking
				isSwiping = false;
				swipeLocked = true;
				return;
			}
			// Horizontal swipe — lock in
			swipeLocked = true;
			isSwiping = true;
		}

		if (!isSwiping) return;

		// Only allow right swipe
		const clampedX = Math.max(0, deltaX);
		// Dampen the motion beyond threshold for a rubber-band feel
		swipeOffsetX =
			clampedX <= SWIPE_THRESHOLD ? clampedX : SWIPE_THRESHOLD + (clampedX - SWIPE_THRESHOLD) * 0.3;
		swipeOffsetX = Math.min(swipeOffsetX, SWIPE_MAX);
	};

	const handleTouchEnd = () => {
		if (isSwiping && swipeOffsetX >= SWIPE_THRESHOLD && onReply) {
			onReply(message);
		}
		swipeOffsetX = 0;
		isSwiping = false;
		swipeLocked = false;
	};

	const loadMessageData = async () => {
		if (message && message?.data === true) {
			const res = await getMessageData(getAccessToken(), channel?.id, message.id);
			if (res) {
				message.data = res;
			}
		}
	};

	$: if (message?.data === true) {
		loadMessageData();
	}

	$: messageFiles = Array.isArray(message?.data?.files)
		? message.data.files.filter((file) => file && typeof file === 'object' && !Array.isArray(file))
		: [];
	$: messageOutput = Array.isArray(message?.data?.output) ? message.data.output : [];
	$: appEmbeds = Array.isArray(message?.data?.app?.embeds) ? message.data.app.embeds : [];
	$: appActions = Array.isArray(message?.data?.app?.actions) ? message.data.app.actions : [];
	$: hasStructuredOutput = buildOutputDisplayItems(messageOutput).length > 0;
</script>

<ConfirmDialog
	bind:show={showDeleteConfirmDialog}
	title={$i18n.t('Delete Message')}
	message={$i18n.t('Are you sure you want to delete this message?')}
	onConfirm={async () => {
		await onDelete();
	}}
/>

{#if message}
	<div
		class="swipe-reply-wrapper relative"
		data-sidebar-no-gesture={disabled || edit ? undefined : ''}
		on:touchstart={handleTouchStart}
		on:touchmove={handleTouchMove}
		on:touchend={handleTouchEnd}
	>
		<!-- Swipe reply indicator -->
		{#if swipeOffsetX > 0}
			<div
				class="swipe-reply-indicator"
				style="opacity: {Math.min(swipeOffsetX / SWIPE_THRESHOLD, 1)}; transform: scale({0.5 +
					Math.min(swipeOffsetX / SWIPE_THRESHOLD, 1) * 0.5});"
			>
				<div
					class="swipe-reply-icon"
					class:swipe-reply-icon--active={swipeOffsetX >= SWIPE_THRESHOLD}
				>
					<ArrowUpLeftAlt className="size-4" />
				</div>
			</div>
		{/if}

		<div
			id="message-{renderedMessageId}"
			class="flex flex-col justify-between w-full max-w-full mx-auto group hover:bg-base-300/5 dark:hover:bg-base-700/5 relative {className
				? className
				: `px-4 ${
						replyToMessage
							? 'border-s-4 border-blue-500 bg-blue-100/10 dark:bg-blue-100/5 ps-3'
							: ''
					} ${
						(message?.reply_to_message?.meta?.model_id ?? message?.reply_to_message?.user_id) ===
						$user?.id
							? 'border-s-4 border-orange-500 bg-orange-100/10 dark:bg-orange-100/5 ps-3'
							: ''
					} ${message?.is_pinned ? 'bg-yellow-100/20 dark:bg-yellow-100/5' : ''}`} {showUserProfile
				? 'pt-2.5 pb-0.5'
				: ''}"
			style="transform: translateX({swipeOffsetX}px); {swipeOffsetX > 0
				? ''
				: 'transition: transform 0.3s cubic-bezier(0.2, 0.9, 0.3, 1);'}"
		>
			{#if !edit && !disabled && !$$slots.header}
				<div class="absolute end-1 -top-3">
					<div
						use:trackActions={showButtons}
						class="absolute end-0 top-0 z-20 flex w-max gap-1 rounded-lg bg-base-0 dark:bg-base-850 shadow-md p-0.5 border border-base-100/30 dark:border-base-850/30"
						style="opacity: 0; pointer-events: none;"
					>
						<slot name="actions">
							{#if onReaction}
								<EmojiPicker
									onClose={() => (showButtons = false)}
									onSubmit={(name) => {
										showButtons = false;
										onReaction(name);
									}}
								>
									<Tooltip content={$i18n.t('Add Reaction')}>
										<button
											aria-label={$i18n.t('Add Reaction')}
											class="hover:bg-base-100 dark:hover:bg-base-800 transition rounded-lg p-1"
											on:click={() => {
												showButtons = true;
											}}
										>
											<FaceSmile />
										</button>
									</Tooltip>
								</EmojiPicker>
							{/if}

							{#if onReply}
								<Tooltip content={$i18n.t('Reply')}>
									<button
										aria-label={$i18n.t('Reply')}
										class="hover:bg-base-100 dark:hover:bg-base-800 transition rounded-lg p-1"
										on:click={() => {
											onReply(message);
										}}
									>
										<ArrowUpLeftAlt className="size-4" />
									</button>
								</Tooltip>
							{/if}

							<Tooltip content={message?.is_pinned ? $i18n.t('Unpin') : $i18n.t('Pin')}>
								<button
									aria-label={message?.is_pinned ? $i18n.t('Unpin') : $i18n.t('Pin')}
									class="hover:bg-base-100 dark:hover:bg-base-800 transition rounded-lg p-1"
									on:click={() => {
										onPin(message);
									}}
								>
									{#if message?.is_pinned}
										<PinSlash className="size-4" />
									{:else}
										<Pin className="size-4" />
									{/if}
								</button>
							</Tooltip>

							{#if !thread && onThread}
								<Tooltip content={$i18n.t('Reply in Thread')}>
									<button
										aria-label={$i18n.t('Reply in Thread')}
										class="hover:bg-base-100 dark:hover:bg-base-800 transition rounded-lg p-1"
										on:click={(event) => {
											onThread(message.id, event.currentTarget);
										}}
									>
										<ChatBubbleOvalEllipsis />
									</button>
								</Tooltip>
							{/if}

							{#if message.user_id === $user?.id || $user?.role === 'admin'}
								{#if onEdit}
									<Tooltip content={$i18n.t('Edit')}>
										<button
											bind:this={editButtonElement}
											aria-label={$i18n.t('Edit')}
											id="edit-message-{renderedMessageId}"
											class="hover:bg-base-100 dark:hover:bg-base-800 transition rounded-lg p-1"
											on:click={async () => {
												edit = true;
												editedContent = message.content;
												await tick();
												const textarea = document
													.getElementById(`message-${renderedMessageId}`)
													?.querySelector('textarea');
												textarea?.focus();
												textarea?.setSelectionRange(textarea.value.length, textarea.value.length);
												textarea?.scrollIntoView({ block: 'center' });
											}}
										>
											<Pencil />
										</button>
									</Tooltip>
								{/if}

								{#if onDelete}
									<Tooltip content={$i18n.t('Delete')}>
										<button
											aria-label={$i18n.t('Delete')}
											class="hover:bg-base-100 dark:hover:bg-base-800 transition rounded-lg p-1"
											on:click={() => (showDeleteConfirmDialog = true)}
										>
											<GarbageBin />
										</button>
									</Tooltip>
								{/if}
							{/if}
						</slot>
					</div>
				</div>
			{/if}

			{#if message?.is_pinned}
				<div class="flex {showUserProfile ? 'mb-0.5' : 'mt-0.5'}">
					<div class="ms-9 flex items-center gap-1 text-[0.6875rem] leading-4">
						<Pin className="size-3 text-yellow-500 dark:text-yellow-300" />
						<span class="text-base-500">{$i18n.t('Pinned')}</span>
					</div>
				</div>
			{/if}

			{#if message?.reply_to_message?.user}
				<div class="relative text-xs mb-1">
					<div
						class="absolute h-3 w-6 start-3 top-2 rounded-ss-lg border-t-[1.5px] border-s-[1.5px] border-base-200 dark:border-base-700 z-0"
					></div>

					<button
						class="ms-9 flex min-w-0 max-w-[calc(100%-2.25rem)] items-center gap-1.5 relative z-0"
						on:click={() => {
							const messageElement = document.getElementById(`message-${replyToMessageId}`);
							if (messageElement) {
								messageElement.scrollIntoView({ behavior: 'smooth', block: 'center' });
								messageElement.classList.add('highlight');
								setTimeout(() => {
									messageElement.classList.remove('highlight');
								}, 2000);
								return;
							}
						}}
					>
						{#if message?.reply_to_message?.meta?.model_id}
							<img
								src={`${WEBUI_API_BASE_URL}/models/model/profile/image?id=${message.reply_to_message.meta.model_id}&v=${$models.find((model) => model.id === message.reply_to_message.meta.model_id)?.info?.updated_at}`}
								alt={message.reply_to_message.meta.model_name ??
									message.reply_to_message.meta.model_id}
								class="size-4 ms-0.5 rounded object-cover"
								on:error={(e) => {
									// LICENSE covers this Open WebUI fallback logo.
									// Do not alter, remove, obscure, or replace it except as LICENSE permits:
									// https://docs.openwebui.com/license.
									if (!e.currentTarget.src.endsWith('/favicon.png'))
										e.currentTarget.src = '/favicon.png';
								}}
							/>
						{:else if message.reply_to_message.app_id}
							{#if message.reply_to_message.user?.profile_image_url}
								<ProfileImage
									src={message.reply_to_message.user.profile_image_url}
									allowExternal
									className="size-4 ms-0.5 rounded!"
								/>
							{:else}
								<Grid className="size-4 ms-0.5" />
							{/if}
						{:else}
							<img
								src={message.reply_to_message.user?.role === 'webhook'
									? `${WEBUI_API_BASE_URL}/channels/webhooks/${message.reply_to_message.user?.id}/profile/image`
									: `${WEBUI_API_BASE_URL}/users/${message.reply_to_message.user?.id}/profile/image`}
								alt={message.reply_to_message.user?.name ?? $i18n.t('Unknown User')}
								class="size-4 ms-0.5 rounded-full object-cover"
							/>
						{/if}

						<div class="max-w-[35%] shrink-0 truncate">
							{message?.reply_to_message.meta?.model_name ??
								message?.reply_to_message.user?.name ??
								$i18n.t('Unknown User')}
						</div>

						<div
							class="text-xs text-base-500 dark:text-base-400 line-clamp-1 min-w-0 flex-1 [&_.markdown-prose]:text-xs!"
						>
							<Markdown
								id={`${contentId}-reply-to`}
								content={getAppMessageText(message?.reply_to_message)}
								allowHtml={!message?.reply_to_message?.app_id}
								allowEmbeds={false}
							/>
						</div>
					</button>
				</div>
			{/if}

			<slot name="header" />
			<div
				class=" flex w-full message-{message.id} "
				id="message-{renderedMessageId}"
				dir={$settings?.chatDirection === 'auto' ? undefined : $settings?.chatDirection}
			>
				{#if !$$slots.header}
					<div class="w-6 shrink-0">
						{#if showUserProfile}
							{#if message?.meta?.model_id}
								<img
									src={`${WEBUI_API_BASE_URL}/models/model/profile/image?id=${message.meta.model_id}&v=${$models.find((model) => model.id === message.meta.model_id)?.info?.updated_at}`}
									alt={message.meta.model_name ?? message.meta.model_id}
									class="size-6 mt-0.5 object-cover rounded-md"
									on:error={(e) => {
										// LICENSE covers this Open WebUI fallback logo.
										// Do not alter, remove, obscure, or replace it except as LICENSE permits:
										// https://docs.openwebui.com/license.
										if (!e.currentTarget.src.endsWith('/favicon.png'))
											e.currentTarget.src = '/favicon.png';
									}}
								/>
							{:else if message.app_id}
								{#if message.user?.profile_image_url}
									<ProfileImage
										src={message.user.profile_image_url}
										allowExternal
										className="size-6 mt-0.5 rounded-lg!"
									/>
								{:else}
									<span
										class="flex size-6 mt-0.5 items-center justify-center rounded-lg bg-base-100 dark:bg-base-800"
										role="img"
										aria-label={$i18n.t('App')}
									>
										<Grid className="size-4" />
									</span>
								{/if}
							{:else if message.user?.role === 'webhook'}
								<ProfileImage
									src={`${WEBUI_API_BASE_URL}/channels/webhooks/${message.user?.id}/profile/image`}
									className={'size-6 mt-0.5 rounded-full!'}
								/>
							{:else}
								<ProfilePreview user={message.user}>
									<ProfileImage
										src={`${WEBUI_API_BASE_URL}/users/${message.user?.id}/profile/image`}
										className={'size-6 mt-0.5 rounded-full!'}
									/>
								</ProfilePreview>
							{/if}
						{:else if message.created_at}
							<div
								class="-mx-1 mt-1 translate-y-px flex items-center justify-center text-[0.6875rem] leading-4 tabular-nums hover-reveal text-base-500 dark:text-base-400"
							>
								<Tooltip
									content={dayjs(message.created_at / 1000000)
										.locale($i18n.language)
										.format('LLLL')}
								>
									{dayjs(message.created_at / 1000000)
										.locale($i18n.language)
										.format('HH:mm')}
								</Tooltip>
							</div>
						{/if}
					</div>
				{/if}
				<div class="flex-auto w-0 {$$slots.header ? '' : 'ps-3'}">
					{#if showUserProfile && !$$slots.header}
						<h3 class="flex min-w-0 items-baseline gap-1.5 leading-5">
							<div
								class=" min-w-0 truncate text-[0.8125rem] font-medium text-base-900 dark:text-base-100"
							>
								{#if message?.meta?.model_id}
									{message?.meta?.model_name ?? message?.meta?.model_id}
								{:else if message.user?.id && !message.app_id && message.user.role !== 'webhook'}
									<button
										type="button"
										class="max-w-full truncate align-bottom font-medium hover:underline"
										on:click={() => appLayout?.openProfile?.(message.user.id)}
									>
										{message.user.name}
									</button>
								{:else}
									{message?.user?.name}
								{/if}
							</div>

							{#if message.app_id}<span class="text-[0.65rem] text-base-500">App</span>{/if}
							{#if message.created_at}
								<div
									class=" shrink-0 translate-y-px text-[0.6875rem] leading-4 text-base-500 dark:text-base-400 font-normal first-letter:capitalize"
								>
									<Tooltip
										content={dayjs(message.created_at / 1000000)
											.locale($i18n.language)
											.format('LLLL')}
									>
										<span class="line-clamp-1">
											{#if dayjs(message.created_at / 1000000)
												.locale($i18n.language)
												.isToday()}
												{dayjs(message.created_at / 1000000)
													.locale($i18n.language)
													.format('LT')}
											{:else}
												{$i18n.t(formatDate(message.created_at / 1000000), {
													LOCALIZED_TIME: dayjs(message.created_at / 1000000)
														.locale($i18n.language)
														.format('LT'),
													LOCALIZED_DATE: dayjs(message.created_at / 1000000)
														.locale($i18n.language)
														.format('L')
												})}
											{/if}
										</span>
									</Tooltip>
								</div>
							{/if}
							<slot name="status" />
						</h3>
					{:else if !$$slots.header}
						<h3 class="sr-only">
							{message?.meta?.model_id
								? (message?.meta?.model_name ?? message?.meta?.model_id)
								: message?.user?.name}
						</h3>
					{/if}

					{#if message?.data === true}
						<div class=" my-2">
							<Skeleton />
						</div>
					{:else if messageFiles.length > 0}
						<div class="my-2.5 w-full flex overflow-x-auto gap-2 flex-wrap">
							{#each messageFiles as file}
								{@const url = typeof file.url === 'string' ? file.url : ''}
								{@const contentType =
									typeof file.content_type === 'string' ? file.content_type : ''}
								{@const name = typeof file.name === 'string' ? file.name : ''}
								{@const type = typeof file.type === 'string' ? file.type : ''}
								{@const fileUrl =
									url.startsWith('data') || url.startsWith('http')
										? url
										: `${WEBUI_API_BASE_URL}/files/${url}${contentType ? '/content' : ''}`}
								<div>
									{#if (type === 'image' || contentType.startsWith('image/')) && url}
										<Image src={fileUrl} alt={name} imageClassName=" max-h-96 rounded-lg" />
									{:else if (type === 'video' || contentType.startsWith('video/')) && url}
										<video src={fileUrl} controls class=" max-h-96 rounded-lg"></video>
									{:else}
										<FileItem
											item={file}
											{url}
											{name}
											{type}
											size={Number.isFinite(file.size) ? file.size : undefined}
											small={true}
										/>
									{/if}
								</div>
							{/each}
						</div>
					{/if}

					{#if edit}
						<div class="py-2">
							<Textarea
								className=" bg-transparent outline-hidden w-full resize-none text-sm leading-[1.375rem]"
								bind:value={editedContent}
								ariaLabel={$i18n.t('Message')}
								onKeydown={(e) => {
									if (e.isComposing || e.keyCode === 229) return;
									if (e.key === 'Escape') {
										cancelEditMessage();
									}

									const isCmdOrCtrlPressed = e.metaKey || e.ctrlKey;
									const isEnterPressed = e.key === 'Enter';

									if (isCmdOrCtrlPressed && isEnterPressed) {
										editMessageConfirmHandler();
									}
								}}
							/>
							<div class=" mt-2 mb-1 flex justify-end text-sm font-normal">
								<div class="flex space-x-1.5">
									<button
										id="close-edit-message-button"
										class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-60 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0"
										on:click={() => {
											cancelEditMessage();
										}}
									>
										{$i18n.t('Cancel')}
									</button>

									<button
										id="confirm-edit-message-button"
										class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
										on:click={() => {
											editMessageConfirmHandler();
										}}
									>
										{$i18n.t('Save')}
									</button>
								</div>
							</div>
						</div>
					{:else}
						<div
							class="min-w-full {$$slots.header
								? '[&_.markdown-prose]:text-[0.8125rem]! [&_.markdown-prose]:leading-5! [&_p]:leading-5!'
								: '[&_.markdown-prose]:text-sm! [&_.markdown-prose]:leading-[1.375rem]!'} {pending
								? 'opacity-50'
								: ''}"
						>
							<slot name="content">
								{#if hasStructuredOutput}
									<StructuredOutputRenderer
										id={renderedMessageId}
										output={messageOutput}
										done={message?.meta?.done ?? false}
										allowEmbeds={false}
									/>
								{:else if (message?.content ?? '').trim() === '' && message?.meta?.model_id}
									<Skeleton />
								{:else}
									<div class="markdown-prose">
										<Markdown id={contentId} content={message.content} allowEmbeds={false} />
									</div>
									{#if message.created_at !== message.updated_at && (message?.meta?.model_id ?? null) === null}<span
											class="text-base-500 text-[0.625rem] ps-1 self-center"
											>({$i18n.t('edited')})</span
										>{/if}
								{/if}
							</slot>
						</div>

						{#if message.app_id && (appEmbeds.length || appActions.length)}
							<div class="mt-2">
								<AppChannelReply
									on:reply
									appId={message.app_id}
									channelId={channel.id}
									source={message}
									reply={{ embeds: appEmbeds, actions: appActions }}
								/>
							</div>
						{/if}

						{#if (message?.reactions ?? []).length > 0}
							<div>
								<div class="flex items-center flex-wrap gap-1 mt-1 mb-1">
									{#each message.reactions as reaction}
										<Tooltip
											content={reaction.users.length === 0
												? `${reaction.count} :${reaction.name}:`
												: $i18n.t('{{NAMES}} reacted with {{REACTION}}', {
														NAMES: reaction.users
															.reduce((acc, u, idx) => {
																const name = u.id === $user?.id ? $i18n.t('You') : u.name;
																const total = reaction.users.length;

																// First three names always added normally
																if (idx < 3) {
																	const separator =
																		idx === 0
																			? ''
																			: idx === Math.min(2, total - 1)
																				? ` ${$i18n.t('and')} `
																				: ', ';
																	return `${acc}${separator}${name}`;
																}

																// More than 4 → "and X others"
																if (idx === 3 && total > 4) {
																	return (
																		acc +
																		` ${$i18n.t('and {{COUNT}} others', {
																			COUNT: total - 3
																		})}`
																	);
																}

																return acc;
															}, '')
															.trim(),
														REACTION: `:${reaction.name}:`
													})}
										>
											<button
												{disabled}
												class="flex min-h-6 items-center gap-1.5 text-sm leading-4 transition rounded-lg px-1.5 py-0.5 cursor-pointer {(reaction.reacted ??
												reaction.users.map((u) => u.id).includes($user?.id))
													? ` bg-blue-300/10 outline outline-1 ${($settings?.highContrastMode ?? false) ? 'outline-blue-500' : 'outline-blue-500/50'}`
													: 'bg-base-300/10 dark:bg-base-500/10 hover:outline hover:outline-base-700/30 dark:hover:outline-base-300/30 hover:outline-1'}"
												on:click={() => {
													if (onReaction) {
														onReaction(reaction.name);
													}
												}}
											>
												<Emoji className="size-3.5" shortCode={reaction.name} />

												{#if (reaction.count ?? reaction.users.length) > 0}
													<div
														class="text-[0.6875rem] font-normal text-base-500 dark:text-base-400"
													>
														{reaction.count ?? reaction.users?.length}
													</div>
												{/if}
											</button>
										</Tooltip>
									{/each}

									{#if onReaction && !disabled}
										<EmojiPicker
											onSubmit={(name) => {
												onReaction(name);
											}}
										>
											<Tooltip content={$i18n.t('Add Reaction')}>
												<button
													type="button"
													aria-label={$i18n.t('Add Reaction')}
													class="flex items-center gap-1.5 bg-base-500/10 hover:outline hover:outline-base-700/30 dark:hover:outline-base-300/30 hover:outline-1 transition rounded-lg p-1 cursor-pointer text-base-500 dark:text-base-400"
												>
													<FaceSmile />
												</button>
											</Tooltip>
										</EmojiPicker>
									{/if}
								</div>
							</div>
						{/if}

						<slot name="footer" />

						{#if !thread && message.reply_count > 0}
							<div class="flex items-center gap-1.5 -mt-0.5 mb-1.5">
								<button
									class="flex min-w-0 items-center text-[0.6875rem] py-1 text-base-500 dark:text-base-400 hover:text-base-700 dark:hover:text-base-300 transition"
									on:click={(event) => {
										onThread(message.id, event.currentTarget);
									}}
								>
									<span class="shrink-0 font-medium me-1">
										{$i18n.t('{{COUNT}} Replies', { COUNT: message.reply_count })}</span
									><span class="truncate">
										{' - '}{$i18n.t('Last reply')}
										{dayjs
											.unix(message.latest_reply_at / 1000000000)
											.locale($i18n.language)
											.fromNow()}</span
									>

									<span class="ms-1">
										<ChevronRight className="size-2.5" strokeWidth="3" />
									</span>
									<!-- {$i18n.t('View Replies')} -->
								</button>
							</div>
						{/if}
					{/if}
				</div>
			</div>
		</div>
	</div>
{/if}

<style>
	.highlight {
		animation: highlightAnimation 2s ease-in-out;
	}

	@keyframes highlightAnimation {
		0% {
			background-color: rgba(0, 60, 255, 0.1);
		}
		100% {
			background-color: transparent;
		}
	}

	/* Swipe-to-reply styles */
	.swipe-reply-wrapper {
		touch-action: pan-y;
	}

	.swipe-reply-indicator {
		position: absolute;
		left: 0.5rem;
		top: 0;
		bottom: 0;
		display: flex;
		align-items: center;
		justify-content: center;
		z-index: 5;
		pointer-events: none;
	}

	.swipe-reply-icon {
		display: flex;
		align-items: center;
		justify-content: center;
		width: 2rem;
		height: 2rem;
		border-radius: 50%;
		background-color: rgba(128, 128, 128, 0.15);
		color: rgba(128, 128, 128, 0.8);
		transition:
			background-color 0.15s,
			color 0.15s;
	}

	.swipe-reply-icon--active {
		background-color: rgba(59, 130, 246, 0.2);
		color: rgb(59, 130, 246);
	}

	:global(.dark) .swipe-reply-icon {
		background-color: rgba(200, 200, 200, 0.1);
		color: rgba(200, 200, 200, 0.6);
	}

	:global(.dark) .swipe-reply-icon--active {
		background-color: rgba(96, 165, 250, 0.2);
		color: rgb(96, 165, 250);
	}
</style>
