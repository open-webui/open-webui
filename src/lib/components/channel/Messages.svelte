<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';

	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	import isToday from 'dayjs/plugin/isToday';
	import isYesterday from 'dayjs/plugin/isYesterday';

	dayjs.extend(relativeTime);
	dayjs.extend(isToday);
	dayjs.extend(isYesterday);
	import { tick, getContext, onMount } from 'svelte';

	import { settings, socket, user } from '$lib/stores';

	import Message from './Messages/Message.svelte';
	import AppChannelReply from './AppChannelReply.svelte';
	import DateSeparator from '../common/DateSeparator.svelte';
	import Loader from '../common/Loader.svelte';
	import Spinner from '../common/Spinner.svelte';
	import Tooltip from '../common/Tooltip.svelte';
	import Grid from '$lib/components/icons/Grid.svelte';
	import {
		addReaction,
		deleteMessage,
		pinMessage,
		removeReaction,
		updateMessage
	} from '$lib/apis/channels';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { needsDateSeparator } from '$lib/utils';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let id = null;
	export let channel = null;
	export let messages = [];
	export let replyToMessage = null;
	export let top = false;
	export let thread = false;

	export let onLoad: Function = () => {};
	export let onReply: Function = () => {};
	export let onThread: Function = () => {};
	export let onPin: Function = () => {};

	let messagesLoading = false;
	$: privateReplyLabel = $i18n.t('Only visible to you');
	let appReplies: Record<string, any> = {};
	let replyLocation = '';
	$: if (replyLocation !== `${channel?.id}:${id}`) {
		replyLocation = `${channel?.id}:${id}`;
		appReplies = {};
	}

	const receiveAppChannelReply = (event: Record<string, any>) => {
		if (event.reply?.type === 'ack') return;
		if (event.channel_id !== channel?.id || (event.parent_id ?? null) !== (thread ? id : null))
			return;
		const key = `${event.message_id}:${event.app_id}`;
		appReplies = { ...appReplies, [key]: event };
	};

	const appEventHandler = (message: { data?: { type?: string; data?: Record<string, any> } }) => {
		if (message?.data?.type !== 'channel:app' || !message.data.data) return;
		receiveAppChannelReply(message.data.data);
	};

	onMount(() => {
		const appSocket = $socket;
		appSocket?.on('events', appEventHandler);
		return () => appSocket?.off('events', appEventHandler);
	});

	const loadMoreMessages = async () => {
		// scroll slightly down to disable continuous loading
		const element = listElement?.closest<HTMLElement>('[id="messages-container"]');
		if (element) element.scrollTop = element.scrollTop + 100;

		messagesLoading = true;

		await onLoad();

		await tick();
		// Stay quiet until a frame has rendered, so screen readers skip the older messages
		await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
		messagesLoading = false;
	};
	let listElement: HTMLElement;
</script>

{#if messages}
	{@const messageList = messages.slice().reverse()}
	<section
		bind:this={listElement}
		aria-labelledby="channel-conversation-{thread ? id : channel?.id}"
	>
		<h2 class="sr-only" id="channel-conversation-{thread ? id : channel?.id}">
			{thread ? $i18n.t('Thread') : (channel?.name ?? $i18n.t('Conversation'))}
		</h2>
		{#if !top}
			<Loader
				on:visible={(e) => {
					console.info('visible');
					if (!messagesLoading) {
						loadMoreMessages();
					}
				}}
			>
				<div class="w-full flex justify-center py-1 text-xs animate-pulse items-center gap-2">
					<Spinner className=" size-4" />
					<div class=" ">{$i18n.t('Loading...')}</div>
				</div>
			</Loader>
		{:else if !thread}
			<div class="px-4 max-w-full mx-auto">
				{#if channel}
					<div class="flex flex-col items-center text-center gap-1 pt-10 pb-4">
						{#if channel?.type === 'dm'}
							<div class="flex mb-1.5">
								{#each channel.users.filter((u) => u.id !== $user?.id).slice(0, 2) as u, index}
									<img
										src={`${WEBUI_API_BASE_URL}/users/${u.id}/profile/image`}
										alt=""
										class="size-10 rounded-full object-cover border-2 border-base-0 dark:border-base-900 {index ===
										1
											? '-ms-3'
											: ''}"
									/>
								{/each}
							</div>
						{/if}

						<Tooltip
							content={$i18n.t('Created {{date}}', {
								date: dayjs(channel.created_at / 1000000)
									.locale($i18n.language)
									.format('MMMM D, YYYY')
							})}
						>
							<div class="text-sm font-medium line-clamp-1">
								{#if channel?.name}
									{channel.name}
								{:else}
									{channel?.users
										?.filter((u) => u.id !== $user?.id)
										.map((u) => u.name)
										.join(', ')}
								{/if}
							</div>
						</Tooltip>
					</div>
				{:else}
					<div class="flex justify-center text-xs text-base-500 dark:text-base-400 py-5">
						{$i18n.t('Start of the channel')}
					</div>
				{/if}
			</div>
		{/if}

		<div
			role="log"
			aria-live={messagesLoading ? 'off' : 'polite'}
			aria-relevant="additions"
			aria-atomic="false"
		>
			<div role="list">
				{#each messageList as message, messageIdx (id ? `${id}-${message.client_id ?? message.id}` : (message.client_id ?? message.id))}
					{@const dateSeparator =
						messageIdx === 0
							? top
							: needsDateSeparator(
									message.created_at / 1000000,
									messageList[messageIdx - 1].created_at / 1000000
								)}
					<div role="listitem">
						{#if dateSeparator}
							<DateSeparator timestamp={message.created_at / 1000000} />
						{/if}
						<Message
							on:reply={(event) =>
								receiveAppChannelReply({ ...event.detail, parent_id: thread ? id : null })}
							{message}
							{channel}
							{thread}
							{id}
							replyToMessage={replyToMessage?.id === message.id}
							disabled={!channel?.write_access || message?.temp_id}
							pending={!!message?.temp_id}
							showUserProfile={messageIdx === 0 ||
								dateSeparator ||
								Object.values(appReplies).some(
									(event) => event.message_id === messageList.at(messageIdx - 1)?.id
								) ||
								messageList.at(messageIdx - 1)?.user_id !== message.user_id ||
								messageList.at(messageIdx - 1)?.user?.id !== message.user?.id ||
								messageList.at(messageIdx - 1)?.meta?.model_id !== message?.meta?.model_id ||
								message?.reply_to_message !== null}
							onDelete={() => {
								messages = messages.filter((m) => m.id !== message.id);

								const res = deleteMessage(getAccessToken(), message.channel_id, message.id).catch(
									(error) => {
										toast.error(`${error}`);
										return null;
									}
								);
							}}
							onEdit={(content) => {
								messages = messages.map((m) => {
									if (m.id === message.id) {
										m.content = content;
									}
									return m;
								});

								const res = updateMessage(getAccessToken(), message.channel_id, message.id, {
									content: content
								}).catch((error) => {
									toast.error(`${error}`);
									return null;
								});
							}}
							onReply={(message) => {
								onReply(message);
							}}
							onPin={async (message) => {
								const pinned = !message.is_pinned;
								const pinnedBy = pinned ? ($user?.id ?? null) : null;
								const pinnedAt = pinned ? Date.now() * 1000000 : null;

								messages = messages.map((m) => {
									if (m.id === message.id) {
										m.is_pinned = pinned;
										m.pinned_by = pinnedBy;
										m.pinned_at = pinnedAt;
									}
									return m;
								});

								onPin(message.id, pinned, pinnedBy, pinnedAt);

								await pinMessage(getAccessToken(), message.channel_id, message.id, pinned).catch(
									(error) => {
										toast.error(`${error}`);
										return null;
									}
								);
							}}
							{onThread}
							onReaction={(name) => {
								if (
									(message?.reactions ?? [])
										.find((reaction) => reaction.name === name)
										?.users?.some((u) => u.id === $user?.id) ??
									false
								) {
									messages = messages.map((m) => {
										if (m.id === message.id) {
											const reaction = m.reactions.find((reaction) => reaction.name === name);

											if (reaction) {
												reaction.users = reaction.users.filter((u) => u.id !== $user?.id);
												reaction.count = reaction.users.length;

												if (reaction.count === 0) {
													m.reactions = m.reactions.filter((r) => r.name !== name);
												}
											}
										}
										return m;
									});

									const res = removeReaction(
										getAccessToken(),
										message.channel_id,
										message.id,
										name
									).catch((error) => {
										toast.error(`${error}`);
										return null;
									});
								} else {
									messages = messages.map((m) => {
										if (m.id === message.id) {
											if (m.reactions) {
												const reaction = m.reactions.find((reaction) => reaction.name === name);

												if (reaction) {
													reaction.users.push({ id: $user?.id, name: $user?.name });
													reaction.count = reaction.users.length;
												} else {
													m.reactions.push({
														name: name,
														users: [{ id: $user?.id, name: $user?.name }],
														count: 1
													});
												}
											}
										}
										return m;
									});

									const res = addReaction(
										getAccessToken(),
										message.channel_id,
										message.id,
										name
									).catch((error) => {
										toast.error(`${error}`);
										return null;
									});
								}
							}}
						/>
						{#each Object.entries(appReplies).filter(([, event]) => event.message_id === message.id) as [key, event] (key)}
							<div
								class="flex gap-3 px-4 pt-3 pb-2"
								data-app-reply={event.app_id}
								dir={$settings?.chatDirection === 'auto' ? undefined : $settings?.chatDirection}
							>
								<span
									class="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-lg bg-base-100 dark:bg-base-800"
									role="img"
									aria-label={$i18n.t('App')}><Grid className="size-4" /></span
								>
								<div class="min-w-0 flex-1">
									<div class="mb-0.5 flex items-baseline gap-1.5 leading-5">
										<span
											class="truncate text-[0.8125rem] font-medium text-base-900 dark:text-base-100"
											>{event.app_name ?? $i18n.t('App')}</span
										>
										<span class="text-[0.65rem] text-base-500">{$i18n.t('App')}</span>
									</div>
									<div class="[&_.markdown-prose]:text-sm! [&_.markdown-prose]:leading-[1.375rem]!">
										{#key event.reply}
											<AppChannelReply
												appId={event.app_id}
												channelId={channel.id}
												reply={event.reply}
											/>
										{/key}
									</div>
									<div
										class="mt-1.5 flex items-center gap-1.5 text-xs text-base-500 dark:text-base-400"
									>
										<span>{privateReplyLabel}</span>
										<span aria-hidden="true">·</span>
										<button
											type="button"
											class="focus-ring rounded hover:text-base-800 hover:underline dark:hover:text-base-200"
											on:click={() => {
												delete appReplies[key];
												appReplies = { ...appReplies };
											}}>{$i18n.t('Dismiss')}</button
										>
									</div>
								</div>
							</div>
						{/each}
					</div>
				{/each}
			</div>
		</div>

		<div class="pb-4"></div>
	</section>
{/if}
