<script lang="ts">
	import { getContext } from 'svelte';
	import { WEBUI_NAME, user } from '$lib/stores';
	import { WEBUI_API_BASE_URL, WEBUI_VERSION } from '$lib/constants';
	import type { ActivityItem } from '$lib/apis/activity';
	import {
		commentLink,
		formatDateDetails,
		formatElapsedShort,
		formatShortDate,
		resourceLink
	} from '$lib/utils';
	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import ClockIcon from '$lib/components/layout/Sidebar/icons/Clock.svelte';
	import Grid from '$lib/components/icons/Grid.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import CheckIcon from '$lib/components/icons/Check.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import MoreHorizontalIcon from '$lib/components/layout/Sidebar/icons/MoreHorizontal.svelte';
	import { activityMoreWaiting, activityView, setActivityView } from '$lib/stores';

	const i18n: any = getContext('i18n');

	let showMenu = false;

	// Submenus as in the sidebar's chat list menu.
	$: menus = [
		{
			label: $i18n.t('Show'),
			key: 'show',
			choices: [
				{ value: '', label: $i18n.t('All') },
				{ value: 'chats', label: $i18n.t('Chats') },
				{ value: 'automations', label: $i18n.t('Automations') },
				{ value: 'tasks', label: $i18n.t('Tasks') },
				{ value: 'channels', label: $i18n.t('Channels') },
				{ value: 'comments', label: $i18n.t('Comments') },
				{ value: 'notes', label: $i18n.t('Notes') },
				{ value: 'calendar', label: $i18n.t('Calendar') },
				{ value: 'knowledge', label: $i18n.t('Knowledge') },
				{ value: 'workspace', label: $i18n.t('Workspace') },
				{ value: 'teams', label: $i18n.t('Teams') }
			]
		},
		{
			label: $i18n.t('From'),
			key: 'actor',
			choices: [
				{ value: '', label: $i18n.t('Everyone') },
				{ value: 'people', label: $i18n.t('People') },
				{ value: 'agents', label: $i18n.t('Agents') }
			]
		},
		{
			label: $i18n.t('Sort by'),
			key: 'sort',
			choices: [
				// Every event, or one row per chat, task or other item, as the old recent chats list was.
				{ value: '', label: $i18n.t('Newest') },
				{ value: 'last_activity', label: $i18n.t('Last activity') }
			]
		}
	] as const;

	export let items: ActivityItem[] = [];
	// Shown when there are no suggestions either, as the suggestions list would.
	export let showIdentifier = false;

	// "45s", "12m", "3h", "5d" for the last week, then a short date.
	const formatTime = (seconds: number) =>
		Date.now() / 1000 - seconds < 7 * 86400
			? formatElapsedShort(seconds)
			: formatShortDate(seconds, $i18n.language);

	// New since the last visit: one timestamp for the whole list, read before this visit moves it.
	const seenAt = Number(localStorage.getItem('activitySeenAt') ?? 0);
	$: newest = Math.max(0, ...items.map((item) => item.created_at ?? 0));
	$: if (newest > Number(localStorage.getItem('activitySeenAt') ?? 0))
		localStorage.setItem('activitySeenAt', String(newest));
	const isNew = (item: ActivityItem) =>
		!!seenAt && !['chat.waiting', 'chat.updated'].includes(item.type) && item.created_at > seenAt;

	const actorName = (item: ActivityItem) =>
		item.actor.type === 'user' && item.actor.id === $user?.id
			? $i18n.t('You')
			: item.actor.name || $i18n.t('Unknown User');

	const objectTitle = (item: ActivityItem) =>
		item.object.type === 'task' && item.object.number
			? `#${item.object.number} ${item.object.title}`
			: item.object.title || $i18n.t('Untitled');

	// The words between the actor and the object, then any after it.
	const describe = (item: ActivityItem): [string, string] => {
		const data = item.data;
		const name = data.member?.name || data.name || '';
		switch (item.type) {
			case 'chat.waiting':
				return [$i18n.t('needs approval in'), ''];
			case 'chat.replied':
				return [$i18n.t('replied in'), ''];
			case 'chat.failed':
				return [$i18n.t('failed in'), ''];
			case 'chat.wrote':
				return [$i18n.t('wrote in'), ''];
			case 'chat.working':
				return [$i18n.t('is working in'), ''];
			case 'chat.created':
				return [$i18n.t('started'), ''];
			case 'chat.shared':
				return [$i18n.t('shared'), ''];
			case 'automation.ran':
				return [$i18n.t('ran'), ''];
			case 'automation.failed':
				return [$i18n.t('failed'), ''];
			case 'task.created':
			case 'note.created':
			case 'knowledge.created':
				return [$i18n.t('created'), ''];
			case 'task.updated':
				if (data.field === 'status' || data.field === 'folder_id')
					return [$i18n.t('moved'), $i18n.t('to {{name}}', { name: $i18n.t(name) })];
				if (data.field === 'assignee_id')
					return data.value
						? [$i18n.t('assigned'), $i18n.t('to {{name}}', { name })]
						: [$i18n.t('unassigned'), ''];
				if (data.field === 'title') return [$i18n.t('renamed'), ''];
				if (data.field === 'priority') return [$i18n.t('changed the priority of'), ''];
				if (data.field === 'due_date') return [$i18n.t('changed the due date of'), ''];
				return [$i18n.t('updated'), ''];
			case 'comment.created':
				return [$i18n.t('commented on'), ''];
			case 'channel.posted':
				return [$i18n.t('posted in'), ''];
			case 'channel.pinned':
				return [$i18n.t('pinned a message in'), ''];
			case 'channel.added':
			case 'team.added':
				return [$i18n.t('added {{name}} to', { name }), ''];
			case 'calendar.scheduled':
				return [$i18n.t('scheduled'), ''];
			case 'calendar.answered':
				if (data.status === 'accepted') return [$i18n.t('accepted'), ''];
				if (data.status === 'declined') return [$i18n.t('declined'), ''];
				return [$i18n.t('said maybe to'), ''];
			case 'knowledge.file_added':
				return [$i18n.t('added {{name}} to', { name: data.file ?? '' }), ''];
			case 'model.saved':
			case 'prompt.saved':
			case 'tool.saved':
			case 'skill.saved':
				return [$i18n.t('saved a new version of'), ''];
		}
		return [$i18n.t('updated'), ''];
	};

	const link = (item: ActivityItem) => {
		const { object, data } = item;
		if (item.type === 'comment.created')
			return commentLink({
				id: data.comment_id,
				resource_type: object.type as any,
				resource_id: object.id,
				target_type: data.target_type ?? null,
				target_id: data.target_id ?? null
			});
		if (object.type === 'chat' && data.message_id)
			return resourceLink('chat', object.id, new URLSearchParams({ message: data.message_id }));
		if (object.type === 'automation')
			return `/automations/${encodeURIComponent(object.id)}?${new URLSearchParams({ run: data.run_id })}`;
		if (object.type === 'channel')
			return data.message_id
				? `/channels/${encodeURIComponent(object.id)}?${new URLSearchParams({
						message: data.message_id,
						thread: data.parent_id ?? data.message_id
					})}`
				: `/channels/${encodeURIComponent(object.id)}`;
		if (object.type === 'calendar_event')
			return `/calendar?${new URLSearchParams({ event: object.id })}`;
		if (object.type === 'team') return `/teams/${encodeURIComponent(object.id)}`;
		return resourceLink(object.type, object.id);
	};
</script>

<div class="w-full px-1 text-left">
	<div class="mb-1 -mx-1 flex items-center justify-between">
		<h3 id="activity-heading" class="text-xs text-base-400 dark:text-base-500">
			{$i18n.t('Activity')}
		</h3>

		<Dropdown bind:show={showMenu} align="end">
			<Tooltip content={$i18n.t('More')}>
				<button
					type="button"
					class="flex items-center justify-center size-5 rounded-lg transition-colors duration-100 {$activityView.show ||
					$activityView.actor
						? 'text-base-500 dark:text-base-400'
						: 'text-base-300 hover:text-base-500 dark:text-base-600 dark:hover:text-base-400'}"
					aria-label={$i18n.t('More')}
				>
					<MoreHorizontalIcon className="size-3.5" strokeWidth="2" />
				</button>
			</Tooltip>

			<div slot="content">
				<DropdownMenu className="min-w-[10.625rem]">
					{#each menus as menu (menu.key)}
						{@const current =
							menu.choices.find((choice) => choice.value === $activityView[menu.key]) ??
							menu.choices[0]}
						<DropdownSub
							contentClass="select-none z-50 max-h-80 overflow-y-auto"
							maxWidth={320}
							sideOffset={6}
						>
							<button
								slot="trigger"
								type="button"
								class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] outline-hidden"
							>
								<span class="min-w-0 flex-1 truncate text-start">{menu.label}</span>
								<span class="truncate text-base-500 dark:text-base-400">{current.label}</span>
								<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
							</button>
							{#each menu.choices as choice (choice.value)}
								<button
									type="button"
									role="menuitemradio"
									aria-checked={choice.value === current.value}
									on:click={() => {
										showMenu = false;
										if (choice.value !== current.value) {
											setActivityView(localStorage.token, { [menu.key]: choice.value });
										}
									}}
								>
									<span class="flex-1 text-start">{choice.label}</span>
									{#if choice.value === current.value}<CheckIcon
											className="size-3! shrink-0"
										/>{/if}
								</button>
							{/each}
						</DropdownSub>
					{/each}
				</DropdownMenu>
			</div>
		</Dropdown>
	</div>

	{#if !items.length}
		<p class="h-[1.6875rem] flex items-center text-[0.8125rem] text-base-400 dark:text-base-500">
			{$i18n.t('No activity')}
		</p>
	{/if}

	<ul aria-labelledby="activity-heading">
		{#each items as item (item.id)}
			{@const [verb, after] = describe(item)}
			{@const fresh = item.data.unread ?? isNew(item)}
			<li>
				<a
					href={link(item)}
					class="group flex items-center gap-2 h-[1.6875rem] -mx-2 px-2 rounded-lg text-[0.8125rem] transition-colors duration-75 hover:bg-base-50 dark:hover:bg-base-850"
					title={formatDateDetails(item.created_at, $i18n.language)}
				>
					<span class="flex size-3.75 shrink-0 items-center justify-center">
						{#if item.data.active}
							<Spinner className="size-3" />
						{:else if item.type === 'chat.waiting'}
							<span
								class="size-1.5 rounded-full bg-yellow-500"
								role="status"
								aria-label={$i18n.t('Waiting for approval')}
							></span>
						{:else if item.actor.type === 'user'}
							<ProfileImage
								src={`${WEBUI_API_BASE_URL}/users/${encodeURIComponent(item.actor.id ?? '')}/profile/image`}
								className="size-3.75 rounded-full!"
							/>
						{:else if item.actor.type === 'model'}
							<ProfileImage
								src={`${WEBUI_API_BASE_URL}/models/model/profile/image?${new URLSearchParams({ id: item.actor.id ?? '', lang: $i18n.language })}`}
								className="size-3.75 rounded-full!"
							/>
						{:else if item.actor.type === 'webhook'}
							<ProfileImage
								src={`${WEBUI_API_BASE_URL}/channels/webhooks/${encodeURIComponent(item.actor.id ?? '')}/profile/image`}
								className="size-3.75 rounded-full!"
							/>
						{:else if item.actor.type === 'app'}
							<Grid className="size-3 text-base-500 dark:text-base-400" />
						{:else}
							<ClockIcon className="size-3 text-base-500 dark:text-base-400" strokeWidth="1.5" />
						{/if}
					</span>
					<span
						dir="auto"
						class="flex-1 min-w-0 truncate text-base-400 dark:text-base-500 transition-colors duration-75 group-hover:text-base-600 dark:group-hover:text-base-300"
					>
						<span class="text-base-800 dark:text-base-200">{actorName(item)}</span>
						{#if item.actor.type === 'app'}
							<span
								class="mx-0.5 rounded px-1 text-[0.625rem] leading-none ring-1 ring-base-200 dark:ring-base-700"
								>{$i18n.t('Bot')}</span
							>
						{/if}
						{verb}
						{#if item.object.type !== 'automation'}
							<span class="text-base-600 dark:text-base-300">{objectTitle(item)}</span>
						{/if}
						{after}
						{#if item.count > 1}
							<span class="tabular-nums">×{item.count}</span>
						{/if}
						{#if item.target}
							· {item.target.title}
						{/if}
					</span>
					{#if fresh}
						<span class="size-1.5 shrink-0 rounded-full bg-sky-500" aria-label={$i18n.t('New')}
						></span>
					{/if}
					<span class="shrink-0 text-xs tabular-nums text-base-400 dark:text-base-600">
						{formatTime(item.created_at)}
					</span>
				</a>
			</li>
		{/each}
	</ul>

	{#if $activityMoreWaiting}
		<p
			class="h-[1.6875rem] flex items-center gap-2 text-[0.8125rem] text-base-400 dark:text-base-500"
		>
			<span class="size-1.5 shrink-0 rounded-full bg-yellow-500" aria-hidden="true"></span>
			{$i18n.t('More chats are waiting for approval')}
		</p>
	{/if}

	{#if showIdentifier}
		<!-- LICENSE covers this Open WebUI footer identifier.
		Do not alter, remove, obscure, or replace it except as LICENSE permits:
		https://docs.openwebui.com/license. -->
		<div class="mt-2 text-xs text-base-600 dark:text-base-400">
			{$WEBUI_NAME} ‧ v{WEBUI_VERSION}
		</div>
	{/if}
</div>
