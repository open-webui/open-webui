<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { WEBUI_NAME, config, user as _user, showSidebar } from '$lib/stores';
	import { goto } from '$app/navigation';
	import { onMount, getContext } from 'svelte';

	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	import localizedFormat from 'dayjs/plugin/localizedFormat';
	dayjs.extend(relativeTime);
	dayjs.extend(localizedFormat);

	import { toast } from 'svelte-sonner';
	import { getChannelMembersById } from '$lib/apis/channels';

	import Pagination from '$lib/components/common/Pagination.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ProfilePreview from '../Messages/Message/ProfilePreview.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Grid from '$lib/components/icons/Grid.svelte';
	import type { App } from '$lib/apis/apps';

	const i18n = getContext<any>('i18n');

	export let channel = null;
	export let apps: App[] = [];
	export let onRemoveApp: ((appId: string) => Promise<void>) | null = null;
	let removingApp = '';
	$: filteredApps = apps.filter((app) =>
		`${app.name} ${app.slug}`.toLowerCase().includes(query.toLowerCase())
	);

	export let onAdd = null;
	export let onRemove = null;

	export let search = true;
	export let sort = true;

	let page = 1;

	let users = null;
	let total = null;

	let query = '';
	let debounceTimer: ReturnType<typeof setTimeout> | null = null;

	let orderBy = 'name'; // default sort key
	let direction = 'asc'; // default sort order

	const setSortKey = (key) => {
		if (!sort) {
			return;
		}

		if (orderBy === key) {
			direction = direction === 'asc' ? 'desc' : 'asc';
		} else {
			orderBy = key;
			direction = 'asc';
		}
		page = 1;
	};

	const getUserList = async () => {
		try {
			const res = await getChannelMembersById(
				getAccessToken(),
				channel.id,
				query,
				orderBy,
				direction,
				page
			).catch((error) => {
				toast.error(`${error}`);
				return null;
			});

			if (res) {
				users = res.users;
				total = res.total;
			}
		} catch (err) {
			console.error(err);
		}
	};

	const handleSearchInput = () => {
		if (channel === null) return;

		clearTimeout(debounceTimer);
		debounceTimer = setTimeout(() => {
			if (page !== 1) {
				page = 1;
			} else {
				getUserList();
			}
		}, 300);
	};

	// Immediate response to page/sort changes
	$: if (channel !== null && page && orderBy && direction) {
		getUserList();
	}
</script>

<div class="flex min-h-0 flex-col">
	{#if users === null || total === null}
		<div class="my-10">
			<Spinner className="size-5" />
		</div>
	{:else}
		<div class="flex shrink-0 items-center justify-between px-2 mb-1">
			<div class="flex gap-1 items-center">
				<span class="text-sm">
					{$i18n.t('Members')}
				</span>
				<span class="text-sm text-base-500">{total + filteredApps.length}</span>
			</div>

			{#if onAdd}
				<div class="">
					<button
						type="button"
						class="inline-flex h-6 items-center gap-1 rounded-lg px-1.5 text-xs font-normal text-base-500 transition hover:bg-base-100 hover:text-base-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 dark:text-base-400 dark:hover:bg-base-800 dark:hover:text-base-100"
						on:click={onAdd}
					>
						<Plus className="size-3" />
						<span>{$i18n.t('Add Member')}</span>
					</button>
				</div>
			{/if}
		</div>
		<!-- <hr class="my-1 border-base-100/5- dark:border-base-850/50" /> -->

		{#if search}
			<div class="flex shrink-0 gap-1 px-1 mb-1">
				<div class=" flex w-full space-x-2">
					<div class="flex flex-1 items-center">
						<div class=" self-center ms-1 me-3">
							<svg
								xmlns="http://www.w3.org/2000/svg"
								viewBox="0 0 20 20"
								fill="currentColor"
								class="w-4 h-4"
							>
								<path
									fill-rule="evenodd"
									d="M9 3.5a5.5 5.5 0 100 11 5.5 5.5 0 000-11zM2 9a7 7 0 1112.452 4.391l3.328 3.329a.75.75 0 11-1.06 1.06l-3.329-3.328A7 7 0 012 9z"
									clip-rule="evenodd"
								/>
							</svg>
						</div>
						<div class="sr-only" aria-live="polite" aria-atomic="true">
							{#if query && total !== null}
								{total === 0
									? $i18n.t('No users were found.')
									: total === 1
										? $i18n.t('1 item')
										: $i18n.t('{{count}} items', { count: total })}
							{/if}
						</div>
						<input
							class=" w-full text-sm pe-4 py-1 rounded-e-xl outline-hidden bg-transparent"
							bind:value={query}
							on:input={handleSearchInput}
							placeholder={$i18n.t('Search')}
							aria-label={$i18n.t('Search')}
						/>
					</div>
				</div>
			</div>
		{/if}

		{#if users.length > 0 || filteredApps.length > 0}
			<div
				class="min-h-0 overflow-y-auto overscroll-contain relative whitespace-nowrap w-full max-w-full"
			>
				<div class=" text-sm text-start text-base-500 dark:text-base-400 w-full max-w-full">
					<!-- <div
						class="text-xs text-base-800 uppercase bg-transparent dark:text-base-200 w-full mb-0.5"
					>
						<div
							class=" border-b-[1.5px] border-base-50/50 dark:border-base-800/10 flex items-center justify-between"
						>
							<button
								type="button"
								class="px-2.5 py-2 cursor-pointer select-none"
								on:click={() => setSortKey('name')}
							>
								<div class="flex gap-1.5 items-center">
									{$i18n.t('Name')}

									{#if orderBy === 'name'}
										<span class="font-normal"
											>{#if direction === 'asc'}
												<ChevronUp className="size-2" />
											{:else}
												<ChevronDown className="size-2" />
											{/if}
										</span>
									{:else}
										<span class="invisible">
											<ChevronUp className="size-2" />
										</span>
									{/if}
								</div>
							</button>

							<button
								type="button"
								class="px-2.5 py-2 cursor-pointer select-none"
								on:click={() => setSortKey('role')}
							>
								<div class="flex gap-1.5 items-center">
									{$i18n.t('Role')}

									{#if orderBy === 'role'}
										<span class="font-normal"
											>{#if direction === 'asc'}
												<ChevronUp className="size-2" />
											{:else}
												<ChevronDown className="size-2" />
											{/if}
										</span>
									{:else}
										<span class="invisible">
											<ChevronUp className="size-2" />
										</span>
									{/if}
								</div>
							</button>
						</div>
					</div> -->
					<div class="w-full">
						{#each filteredApps as app (app.id)}
							<div class="text-xs flex items-center justify-between">
								<div class="px-2 py-1.5 font-normal text-base-900 dark:text-base-0 flex-1 min-w-0">
									<div class="flex items-center gap-2">
										<div
											class="size-6 rounded-lg bg-base-100 dark:bg-base-850 flex items-center justify-center shrink-0"
										>
											{#if app.data.manifest.profile_image_url}
												<ProfileImage
													src={app.data.manifest.profile_image_url}
													allowExternal
													className="size-6 rounded-lg!"
												/>
											{:else}<Grid className="size-3.5" />{/if}
										</div>
										<span class="truncate">{app.name}</span>
									</div>
								</div>
								<div class="px-2 py-1 flex items-center gap-1 translate-y-0.5">
									<Badge type="muted" content={$i18n.t('App')} />
									{#if onRemoveApp}
										<button
											type="button"
											aria-label={$i18n.t('Remove {{name}}', { name: app.name })}
											disabled={!!removingApp}
											class="rounded-lg py-1 transition disabled:opacity-50 hover:text-base-900 dark:hover:text-base-100 text-base-500 dark:text-base-400 px-0"
											on:click={async () => {
												removingApp = app.id;
												try {
													await onRemoveApp?.(app.id);
												} finally {
													removingApp = '';
												}
											}}><XMark /></button
										>
									{/if}
								</div>
							</div>
						{/each}
						{#each users as user, userIdx (user.id)}
							<div class=" dark:border-base-850 text-xs flex items-center justify-between">
								<div class="px-2 py-1.5 font-normal text-base-900 dark:text-base-0 flex-1 min-w-0">
									<div class="flex items-center gap-2">
										<ProfilePreview {user} side="right" align="center" sideOffset={6}>
											<img
												class="rounded-2xl w-6 h-6 object-cover flex-shrink-0"
												src={`${WEBUI_API_BASE_URL}/users/${user.id}/profile/image`}
												alt="user"
											/>
										</ProfilePreview>
										<Tooltip content={user.email} placement="top-start" className="flex min-w-0">
											<div class="font-normal truncate">{user.name}</div>
										</Tooltip>

										{#if user?.archived_at}
											<Badge type="muted" content={$i18n.t('Archived')} />
										{:else if user?.is_active}
											<div>
												<span class="relative flex size-1.5">
													<span
														class="absolute inline-flex h-full w-full motion-safe:animate-ping rounded-full bg-green-400 opacity-75"
													></span>
													<span class="relative inline-flex size-1.5 rounded-full bg-green-500"
													></span>
												</span>
											</div>
										{/if}
									</div>
								</div>

								<div class="px-2 py-1 flex items-center gap-1 translate-y-0.5">
									<div class=" ">
										<Badge
											type={user.role === 'admin'
												? 'info'
												: user.role === 'user'
													? 'success'
													: 'muted'}
											content={$i18n.t(user.role)}
										/>
									</div>

									{#if onRemove}
										<div>
											<button
												aria-label={$i18n.t('Remove {{name}}', { name: user.name })}
												class="rounded-full py-1 transition disabled:opacity-50 disabled:cursor-not-allowed hover:text-base-900 dark:hover:text-base-100 text-base-500 dark:text-base-400 px-0"
												type="button"
												disabled={user.id === $_user?.id}
												on:click={() => {
													onRemove(user.id);
												}}
											>
												<XMark />
											</button>
										</div>
									{/if}
								</div>
							</div>
						{/each}
					</div>
				</div>
			</div>

			{#if total > 30}
				<div class="shrink-0">
					<Pagination bind:page count={total} perPage={30} />
				</div>
			{/if}
		{:else}
			<div class="text-base-500 text-xs text-center py-5 px-10">
				{$i18n.t('No users were found.')}
			</div>
		{/if}
	{/if}
</div>
