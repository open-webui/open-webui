<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getPageContext } from '$lib/utils/page';
	const { goto } = getPageContext();

	import { getContext, onMount } from 'svelte';
	import { toast } from 'svelte-sonner';
	import dayjs, { getDayjsLocale } from '$lib/dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';

	dayjs.extend(relativeTime);

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	import { user as _user } from '$lib/stores';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { getDMChannelByUserId } from '$lib/apis/channels';

	import ChatBubbleOval from '$lib/components/icons/ChatBubbleOval.svelte';
	import ClockRotateRight from '$lib/components/icons/ClockRotateRight.svelte';
	import GlobeAlt from '$lib/components/icons/GlobeAlt.svelte';

	import Emoji from '$lib/components/common/Emoji.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	export let user: {
		id: string;
		name: string;
		is_active?: boolean;
		archived_at?: number | null;
		last_active_at?: number | null;
		timezone?: string | null;
		status_emoji?: string | null;
		status_message?: string | null;
		bio?: string | null;
		groups?: { name: string }[] | null;
	} | null = null;

	let now = new Date();
	let localTime = '';

	$: canMessage = !!user && $_user?.id !== user.id && !user.archived_at;

	$: lastSeen = user?.last_active_at
		? dayjs(user.last_active_at * 1000)
				.locale(getDayjsLocale($i18n.language))
				.from(now)
		: '';
	$: lastSeenTimestamp = user?.last_active_at
		? new Date(user.last_active_at * 1000).toLocaleString($i18n.language, {
				dateStyle: 'medium',
				timeStyle: 'long'
			})
		: '';

	$: {
		localTime = '';
		if (user?.timezone) {
			try {
				localTime = now.toLocaleTimeString($i18n.language, {
					timeZone: user.timezone,
					hour: 'numeric',
					minute: '2-digit',
					timeZoneName: 'short'
				});
			} catch {
				// Older profiles may contain a timezone the browser cannot resolve.
			}
		}
	}

	onMount(() => {
		const interval = setInterval(() => (now = new Date()), 30_000);
		return () => clearInterval(interval);
	});

	const directMessageHandler = async () => {
		if (!user) {
			return;
		}

		const res = await getDMChannelByUserId(getAccessToken(), user.id).catch((error) => {
			console.error('Error fetching DM channel:', error);
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			goto(`/channels/${res.id}`);
		}
	};
</script>

{#if user}
	<div class="text-xs">
		<div class="px-3 pt-3 pb-2">
			<div class="flex items-center gap-2">
				<img
					src={`${WEBUI_API_BASE_URL}/users/${user.id}/profile/image`}
					class="size-7 shrink-0 rounded-full object-cover"
					alt=""
				/>
				<div class="min-w-0 flex-1">
					<div
						class="truncate text-[0.8125rem] font-medium leading-4 text-base-900 dark:text-base-100"
						title={user.name}
					>
						{user.name}
					</div>
					<div
						class="-mt-0.25 flex items-center gap-1.5 text-[0.6875rem] leading-4 text-base-500 dark:text-base-400"
					>
						<span
							class="size-1.5 shrink-0 rounded-full {!user.archived_at && user.is_active
								? 'bg-green-500'
								: 'bg-base-400'}"
							aria-hidden="true"
						></span>
						<span
							>{user.archived_at
								? $i18n.t('Archived')
								: user.is_active
									? $i18n.t('Active')
									: $i18n.t('Away')}</span
						>
					</div>
				</div>
			</div>

			{#if user.status_emoji || user.status_message}
				<div class="mt-2.5">
					<Tooltip content={user.status_message ?? undefined}>
						<div class="flex min-w-0 items-start gap-1.5 text-base-700 dark:text-base-300">
							{#if user.status_emoji}
								<div class="flex h-4 shrink-0 items-center">
									<Emoji className="size-3.5" shortCode={user.status_emoji} />
								</div>
							{/if}
							{#if user.status_message}
								<div class="min-w-0 line-clamp-2 text-start leading-4">{user.status_message}</div>
							{/if}
						</div>
					</Tooltip>
				</div>
			{/if}

			{#if user.bio}
				<div class="mt-2">
					<Tooltip content={user.bio}>
						<div
							class="line-clamp-3 text-start leading-[1.125rem] text-base-500 dark:text-base-400"
						>
							{user.bio}
						</div>
					</Tooltip>
				</div>
			{/if}

			{#if (user.groups ?? []).length > 0}
				<div class="mt-2 flex max-h-16 flex-wrap gap-1 overflow-y-auto scrollbar-hover">
					{#each user.groups as group}
						<span
							class="max-w-full break-words rounded-md bg-base-50 px-1.5 py-0.5 text-[0.6875rem] leading-4 text-base-600 dark:bg-base-800/50 dark:text-base-400"
						>
							{group.name}
						</span>
					{/each}
				</div>
			{/if}
		</div>

		{#if lastSeen || localTime || canMessage}
			<div class="border-t border-base-50/60 p-1.5 dark:border-base-800/30">
				{#if lastSeen || localTime}
					<dl class="text-[0.625rem] leading-[0.875rem] text-base-500 dark:text-base-400">
						{#if localTime}
							<div class="flex items-start gap-1.5 px-1.5 py-0.5">
								<dt class="shrink-0 pt-px">
									<Tooltip content={$i18n.t('Local time')}>
										<GlobeAlt className="size-3" />
										<span class="sr-only">{$i18n.t('Local time')}</span>
									</Tooltip>
								</dt>
								<dd title={user.timezone}>{localTime}</dd>
							</div>
						{/if}
						{#if lastSeen}
							<div class="flex items-start gap-1.5 px-1.5 py-0.5">
								<dt class="shrink-0 pt-px">
									<Tooltip content={$i18n.t('Last seen')}>
										<ClockRotateRight className="size-3" />
										<span class="sr-only">{$i18n.t('Last seen')}</span>
									</Tooltip>
								</dt>
								<dd>
									<Tooltip content={lastSeenTimestamp}>
										<span>{lastSeen}</span>
									</Tooltip>
								</dd>
							</div>
						{/if}
					</dl>
				{/if}
				{#if canMessage}
					{#if lastSeen || localTime}
						<div class="-mx-1.5 my-1 border-t border-base-50/60 dark:border-base-800/30"></div>
					{/if}
					<button
						class="flex w-full items-center gap-2 rounded-lg px-3 py-1.5 text-start text-xs text-base-700 transition-colors hover:bg-base-50/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-base-400 dark:text-base-300 dark:hover:bg-base-800/60"
						type="button"
						on:click={directMessageHandler}
					>
						<ChatBubbleOval className="size-3.5 shrink-0" />
						<span>{$i18n.t('Message')}</span>
					</button>
				{/if}
			</div>
		{/if}
	</div>
{/if}
