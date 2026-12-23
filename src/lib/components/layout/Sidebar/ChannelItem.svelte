<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	import { onMount, getContext, tick, onDestroy } from 'svelte';
	const i18n = getContext('i18n');

	import { channels, mobile, settings, showSidebar, user } from '$lib/stores';
	import { getUserActiveStatusById } from '$lib/apis/users';
	import { updateChannelById, updateChannelMemberActiveStatusById } from '$lib/apis/channels';
	import { WEBUI_API_BASE_URL } from '$lib/constants';

	import ChannelModal from './ChannelModal.svelte';
	import ChannelMenu from '$lib/components/channel/ChannelMenu.svelte';
	import ProfilePreview from '$lib/components/channel/Messages/Message/ProfilePreview.svelte';
	import Emoji from '$lib/components/common/Emoji.svelte';
	import HashtagIcon from '$lib/components/icons/Hashtag.svelte';
	import LockIcon from '$lib/components/icons/Lock.svelte';
	import UserIcon from './icons/User.svelte';

	export let onUpdate: Function = () => {};

	export let className = '';
	export let channel;

	let showEditChannelModal = false;

	let itemElement: HTMLElement;

	const hasPublicReadGrant = (grants: any) =>
		Array.isArray(grants) &&
		grants.some(
			(grant) =>
				grant?.principal_type === 'user' &&
				grant?.principal_id === '*' &&
				grant?.permission === 'read'
		);

	const isPublicChannel = (channel: any): boolean => {
		if (channel?.type === 'group') {
			if (typeof channel?.is_private === 'boolean') {
				return !channel.is_private;
			}
			return hasPublicReadGrant(channel?.access_grants);
		}
		return hasPublicReadGrant(channel?.access_grants);
	};

	const formatUnreadCount = (count: number) =>
		new Intl.NumberFormat(undefined, {
			notation: 'compact',
			compactDisplay: 'short'
		}).format(count);
</script>

{#if showEditChannelModal}
	<ChannelModal
		bind:show={showEditChannelModal}
		{channel}
		edit={true}
		{onUpdate}
		onSubmit={async (payload: any) => {
			const { name, is_private, group_ids, user_ids } = payload ?? {};
			const res = await updateChannelById(getAccessToken(), channel.id, {
				name,
				is_private,
				group_ids,
				user_ids
			}).catch((error) => {
				toast.error(`${error}`);
			});

			if (res) {
				toast.success($i18n.t('Channel updated successfully'));
			}

			onUpdate();
		}}
	/>
{/if}

<div
	id="sidebar-channel-item"
	bind:this={itemElement}
	class:opacity-60={channel?.is_channel_muted && !($settings?.highContrastMode ?? false)}
	class:opacity-80={channel?.is_channel_muted && ($settings?.highContrastMode ?? false)}
	class=" w-full {className} rounded-xl flex relative group hover:bg-base-100 dark:hover:bg-base-900 {channel?.type ===
	'dm'
		? 'px-1 py-[0.1875rem]'
		: 'p-1'}  {channel?.unread_count > 0 && !channel?.is_channel_muted
		? 'font-normal dark:text-base-0 text-base-1000'
		: ' dark:text-base-400 text-base-600'} cursor-pointer select-none"
>
	{#if channel?.type === 'dm' && channel?.users}
		{@const channelMembers = channel.users.filter((u) => u.id !== $user?.id)}
		<div class="self-center me-1">
			<div class="flex ms-[0.0625rem] me-0.5 relative">
				{#each channelMembers.slice(0, 2) as u, index}
					<div
						class={index === 1
							? ($settings?.highContrastMode ?? false)
								? 'ms-0.5'
								: '-ms-2.5'
							: ''}
					>
						<ProfilePreview user={u} onClick={() => itemElement?.querySelector('a')?.click()}>
							<img
								src={`${WEBUI_API_BASE_URL}/users/${u.id}/profile/image`}
								alt={u.name}
								class="size-5.5 rounded-full border-2 border-base-0 dark:border-base-900"
							/>
						</ProfilePreview>
					</div>
				{/each}

				{#if channelMembers.length === 1}
					<div class="absolute bottom-0 end-0 pointer-events-none">
						<span class="relative flex size-2">
							{#if channelMembers[0]?.is_active}
								<span
									class="absolute inline-flex h-full w-full motion-safe:animate-ping rounded-full bg-green-400 opacity-75"
								></span>
							{/if}
							<span
								class="relative inline-flex size-2 rounded-full {channelMembers[0]?.is_active
									? 'bg-green-500'
									: 'bg-base-300 dark:bg-base-700'} border-[1.5px] border-base-0 dark:border-base-900"
							></span>
						</span>
					</div>
				{/if}
			</div>
		</div>
	{/if}
	<a
		class="min-w-0 flex flex-1"
		href="/channels/{channel.id}"
		title={channel?.is_channel_muted
			? $i18n.t('Muted. Direct @mentions can still notify you.')
			: undefined}
		on:click={() => {
			console.log(channel);

			if ($channels) {
				channels.set(
					$channels.map((ch) => {
						if (ch.id === channel.id) {
							ch.unread_count = 0;
						}
						return ch;
					})
				);
			}

			if ($mobile) {
				showSidebar.set(false);
			}
		}}
		draggable="true"
	>
		<div class="flex min-w-0 flex-1 items-center gap-1">
			{#if channel?.type === 'dm'}
				{#if !channel?.users}
					<UserIcon className="size-4 ms-1 me-0.5" strokeWidth="1.5" />
				{/if}
			{:else}
				<div class="size-4 shrink-0 justify-center flex items-center ms-1">
					{#if isPublicChannel(channel)}
						<HashtagIcon className="size-3" strokeWidth="1.8" />
					{:else}
						<LockIcon className="size-3.5" strokeWidth="1.7" />
					{/if}
				</div>
			{/if}

			<div class="text-start self-center min-w-0 flex-1 pe-1 flex items-center gap-1.5">
				{#if channel?.name}
					<span class="min-w-0 truncate">
						{channel.name}
					</span>
				{:else}
					<span class="min-w-0 truncate">
						{channel?.users
							?.filter((u) => u.id !== $user?.id)
							.map((u) => u.name)
							.join(', ')}
					</span>

					{#if channel?.users?.length === 2}
						{@const dmUser = channel.users.find((u) => u.id !== $user?.id)}

						{#if dmUser?.status_emoji || dmUser?.status_message}
							<span class="min-w-0 flex gap-1.5">
								{#if dmUser?.status_emoji}
									<div class=" self-center shrink-0">
										<Emoji className="size-3.5" shortCode={dmUser?.status_emoji} />
									</div>
								{/if}

								<div class="min-w-0 truncate italic">
									{dmUser?.status_message}
								</div>
							</span>
						{/if}
					{/if}
				{/if}

				{#if channel?.is_channel_muted}
					<span class="sr-only">{$i18n.t('Mentions only')}</span>
				{/if}

				{#if channel?.unread_count > 0 && !channel?.is_channel_muted}
					<div
						class="inline-flex h-4 min-w-4 shrink-0 items-center justify-center rounded-md bg-sky-500/10 px-1 text-[0.625rem] font-semibold leading-4 text-sky-600 dark:bg-sky-400/10 dark:text-sky-300"
						title={$i18n.t('Unread')}
					>
						{formatUnreadCount(channel.unread_count)}
					</div>
				{/if}
			</div>
		</div>
	</a>

	<div class="ms-0.5 me-1 self-center shrink-0">
		<ChannelMenu
			{channel}
			sidebar
			onEdit={channel.type !== 'dm' && ($user?.role === 'admin' || channel.user_id === $user?.id)
				? () => {
						showEditChannelModal = true;
					}
				: undefined}
			onHide={channel.type === 'dm'
				? async () => {
						try {
							await updateChannelMemberActiveStatusById(getAccessToken(), channel.id, false);
							channels.update((items) => items.filter((item) => item.id !== channel.id));
						} catch (error) {
							toast.error(`${error}`);
						}
					}
				: undefined}
		/>
	</div>
</div>
