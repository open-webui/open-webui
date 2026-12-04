<script lang="ts">
	import { withListFocus } from '$lib/utils/listFocus';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { adminUserCount, config, settings, user } from '$lib/stores';
	import { getContext, onDestroy, onMount } from 'svelte';

	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	import localizedFormat from 'dayjs/plugin/localizedFormat';
	dayjs.extend(relativeTime);
	dayjs.extend(localizedFormat);

	import { toast } from 'svelte-sonner';

	import { getUsers, deleteUserById } from '$lib/apis/users';
	import { getGroups } from '$lib/apis/groups';

	import Pagination from '$lib/components/common/Pagination.svelte';
	import ChatBubbles from '$lib/components/icons/ChatBubbles.svelte';
	import EditPencil from '$lib/components/icons/EditPencil.svelte';
	import Eye from '$lib/components/icons/Eye.svelte';
	import Trash from '$lib/components/icons/Trash.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';

	import EditUserModal from '$lib/components/admin/Users/UserList/EditUserModal.svelte';
	import UserChatsModal from '$lib/components/admin/Users/UserList/UserChatsModal.svelte';
	import AddUserModal from '$lib/components/admin/Users/UserList/AddUserModal.svelte';

	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';

	import FileNavIcon from '$lib/components/chat/FileNav/Icon.svelte';
	import FilterMenu from '$lib/components/workspace/common/FilterMenu.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import Banner from '$lib/components/common/Banner.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ProfilePreview from '$lib/components/channel/Messages/Message/ProfilePreview.svelte';
	import UserPreviewModal from '$lib/components/admin/UserPreviewModal.svelte';

	let searchInput: HTMLInputElement;
	let listElement: HTMLElement;
	const i18n: any = getContext('i18n');

	let page = 1;

	let users = null;
	let total = null;

	let query = '';
	let searchDebounceTimer: ReturnType<typeof setTimeout>;
	let searchController: AbortController;
	let orderBy = 'created_at'; // default sort key
	let direction = 'asc'; // default sort order

	let roleFilter = '';
	let groupFilter = '';
	let groups: { id: string; name: string }[] = [];

	let selectedUser = null;

	let showDeleteConfirmDialog = false;
	let showAddUserModal = false;

	let showUserChatsModal = false;
	let showEditUserModal = false;
	let showUserPreviewModal = false;

	const deleteUserHandler = async (id) => {
		const res = await deleteUserById(localStorage.token, id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		// if the user is deleted and the current page has only one user, go back to the previous page
		if (users.length === 1 && page > 1) {
			page -= 1;
		}

		if (res) {
			await getUserList();
		}
	};

	const sortState = (key, orderBy, direction) =>
		orderBy === key ? (direction === 'asc' ? 'ascending' : 'descending') : 'none';

	const setSortKey = (key) => {
		if (orderBy === key) {
			direction = direction === 'asc' ? 'desc' : 'asc';
		} else {
			orderBy = key;
			direction = key === 'created_at' || key === 'last_active_at' ? 'desc' : 'asc';
		}
		page = 1;
	};

	$: roleClass = (role) => {
		// Measured from the reference role pill: an indigo label (lighter in dark mode) over an 18%
		// wash of indigo. Users get the same treatment in green; pending stays quiet.
		if (role === 'admin') {
			return ($settings?.highContrastMode ?? false)
				? 'text-[#434eb8] bg-[#5e6ad2]/[0.18] dark:text-[#919eff]'
				: 'text-[#5e6ad2] bg-[#5e6ad2]/[0.18] dark:text-[#919eff]';
		}
		if (role === 'user') {
			return ($settings?.highContrastMode ?? false)
				? 'text-emerald-800 bg-emerald-500/[0.18] dark:text-emerald-400'
				: 'text-emerald-600 bg-emerald-500/[0.18] dark:text-emerald-400';
		}
		return 'text-base-400 bg-base-500/5 dark:text-base-600';
	};

	const getUserList = async () => {
		searchController?.abort();
		searchController = new AbortController();
		const { signal } = searchController;
		try {
			const res = await getUsers(
				localStorage.token,
				query,
				orderBy,
				direction,
				roleFilter,
				groupFilter,
				page,
				signal
			).catch((error) => {
				toast.error(`${error}`);
				return null;
			});

			if (res && !signal.aborted) {
				users = res.users;
				total = res.total;
				adminUserCount.set(total);
			}
		} catch (err) {
			console.error(err);
		}
	};

	const handleSearchInput = () => {
		searchController?.abort();
		clearTimeout(searchDebounceTimer);
		searchDebounceTimer = setTimeout(() => {
			if (page !== 1) {
				page = 1;
			} else {
				getUserList();
			}
		}, 300);
	};

	// Filters restart from the first page; changing the page fetches on its own.
	const applyFilters = () => {
		if (page !== 1) {
			page = 1;
		} else {
			getUserList();
		}
	};

	$: if (page !== null && orderBy !== null && direction !== null) {
		getUserList();
	}

	onMount(async () => {
		groups = (await getGroups(localStorage.token).catch(() => null)) ?? [];
	});

	onDestroy(() => {
		searchController?.abort();
		clearTimeout(searchDebounceTimer);
	});
</script>

<ConfirmDialog
	bind:show={showDeleteConfirmDialog}
	on:confirm={() => withListFocus(listElement, selectedUser.id, deleteUserHandler, searchInput)}
/>

<AddUserModal
	bind:show={showAddUserModal}
	on:save={async () => {
		getUserList();
	}}
/>

<EditUserModal
	bind:show={showEditUserModal}
	{selectedUser}
	sessionUser={$user}
	on:save={async () => {
		getUserList();
	}}
/>

{#if selectedUser}
	<UserChatsModal bind:show={showUserChatsModal} user={selectedUser} />
{/if}

{#if ($config?.license_metadata?.seats ?? null) !== null && total && total > $config?.license_metadata?.seats}
	<div class=" mt-1 mb-2 text-xs text-red-500">
		<Banner
			className="mx-0"
			banner={{
				type: 'error',
				title: $i18n.t('License Error'),
				content: $i18n.t(
					'Exceeded the number of seats in your license. Please contact support to increase the number of seats.'
				)
			}}
		/>
	</div>
{/if}

{#if users === null || total === null}
	<div class="my-10">
		<Spinner className="size-5" />
	</div>
{:else}
	<div class="sticky top-0 z-10 bg-base-0 dark:bg-base-900">
		<div class="flex h-8 items-center gap-1">
			<label
				class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
			>
				<FileNavIcon name="search" size={14} class="shrink-0" />
				<input
					class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
					bind:this={searchInput}
					bind:value={query}
					on:input={handleSearchInput}
					aria-label={$i18n.t('Search')}
					placeholder={$i18n.t('Search')}
				/>
				{#if query}
					<button
						type="button"
						class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
						aria-label={$i18n.t('Clear search')}
						on:click={() => {
							query = '';
							handleSearchInput();
							searchInput?.focus();
						}}
					>
						<XMark className="size-3" strokeWidth="2" />
					</button>
				{/if}
			</label>

			<div class="flex shrink-0 items-center gap-1">
				<FilterMenu
					sections={[
						{
							label: $i18n.t('Role'),
							value: roleFilter,
							items: [
								{ value: 'admin', label: $i18n.t('Admin') },
								{ value: 'user', label: $i18n.t('User') },
								{ value: 'pending', label: $i18n.t('Pending') }
							],
							onChange: (value: string) => {
								roleFilter = value;
								applyFilters();
							}
						},
						...(groups.length > 0
							? [
									{
										label: $i18n.t('Group'),
										value: groupFilter,
										items: groups.map((group) => ({ value: group.id, label: group.name })),
										onChange: (value: string) => {
											groupFilter = value;
											applyFilters();
										}
									}
								]
							: []),
						{
							label: $i18n.t('Sort'),
							value: orderBy === 'created_at' ? '' : orderBy,
							items: [
								{ value: 'name', label: $i18n.t('Name') },
								{ value: 'email', label: $i18n.t('Email') },
								{ value: 'role', label: $i18n.t('Role') },
								{ value: 'last_active_at', label: $i18n.t('Last Active') }
							],
							onChange: (value: string) => {
								orderBy = value || 'created_at';
								direction = value === 'last_active_at' ? 'desc' : 'asc';
								page = 1;
							}
						}
					]}
				/>
				<button
					type="button"
					class="relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0"
					aria-label={$i18n.t('Add User')}
					title={$i18n.t('Add User')}
					on:click={() => {
						showAddUserModal = !showAddUserModal;
					}}
				>
					<Plus className="size-3.5" strokeWidth="2" />
				</button>
			</div>
		</div>
	</div>

	<div class="scrollbar-hidden relative whitespace-nowrap overflow-x-auto max-w-full">
		<table class="w-full text-sm text-left text-base-500 dark:text-base-400 table-auto max-w-full">
			<!-- Buttons reset text-transform, so the sortable headers get uppercase too. -->
			<thead
				class="text-xs text-base-800 uppercase bg-transparent dark:text-base-200 [&_button]:uppercase"
			>
				<tr class=" border-b-[1.5px] border-base-50 dark:border-base-850/30">
					<th
						scope="col"
						class="font-normal select-none"
						aria-sort={sortState('name', orderBy, direction)}
					>
						<button
							type="button"
							class="flex w-full gap-1.5 items-center px-2.5 py-1.5"
							on:click={() => setSortKey('name')}
						>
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
						</button>
					</th>
					<th
						scope="col"
						class="font-normal select-none"
						aria-sort={sortState('role', orderBy, direction)}
					>
						<button
							type="button"
							class="flex w-full gap-1.5 items-center px-2.5 py-1.5"
							on:click={() => setSortKey('role')}
						>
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
						</button>
					</th>
					<th
						scope="col"
						class="font-normal select-none"
						aria-sort={sortState('email', orderBy, direction)}
					>
						<button
							type="button"
							class="flex w-full gap-1.5 items-center px-2.5 py-1.5"
							on:click={() => setSortKey('email')}
						>
							{$i18n.t('Email')}

							{#if orderBy === 'email'}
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
						</button>
					</th>

					<!-- Not sortable: counted per page from each user's memberships. -->
					<th scope="col" class="px-2.5 py-1.5 font-normal select-none">{$i18n.t('Groups')}</th>
					{#if $config?.features?.enable_teams}
						<th scope="col" class="px-2.5 py-1.5 font-normal select-none">{$i18n.t('Teams')}</th>
					{/if}

					<th
						scope="col"
						class="font-normal select-none"
						aria-sort={sortState('last_active_at', orderBy, direction)}
					>
						<button
							type="button"
							class="flex w-full gap-1.5 items-center px-2.5 py-1.5"
							on:click={() => setSortKey('last_active_at')}
						>
							{$i18n.t('Last Active')}
							<!-- {$i18n.t('Last Modified')} -->

							{#if orderBy === 'last_active_at'}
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
						</button>
					</th>
					<th
						scope="col"
						class="font-normal select-none"
						aria-sort={sortState('created_at', orderBy, direction)}
					>
						<button
							type="button"
							class="flex w-full gap-1.5 items-center px-2.5 py-1.5"
							on:click={() => setSortKey('created_at')}
						>
							{$i18n.t('Created at')}
							{#if orderBy === 'created_at'}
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
						</button>
					</th>

					<th scope="col" class="px-2.5 py-1.5 font-normal text-right"
						><span class="sr-only">{$i18n.t('Actions')}</span></th
					>
				</tr>
			</thead>
			<tbody bind:this={listElement} class="">
				{#each users as user (user.id)}
					<tr class="dark:border-base-850 text-xs">
						<td class="px-3 py-1.5 font-normal text-base-900 dark:text-base-0 max-w-48">
							<div class="flex items-center gap-2">
								<ProfilePreview {user} side="right" align="center" sideOffset={6}>
									<img
										class="rounded-full size-5.5 object-cover flex-shrink-0"
										src={`${WEBUI_API_BASE_URL}/users/${user.id}/profile/image`}
										alt="user"
										on:error={(e) => {
											// LICENSE covers this Open WebUI fallback logo.
											// Do not alter, remove, obscure, or replace it except as LICENSE permits:
											// https://docs.openwebui.com/license.
											e.currentTarget.src = '/favicon.png';
										}}
									/>
								</ProfilePreview>

								<div class="font-normal truncate">{user.name}</div>

								{#if user?.last_active_at && Date.now() / 1000 - user.last_active_at < 180}
									<div>
										<span class="relative flex size-1.5">
											<span
												class="absolute inline-flex h-full w-full animate-ping rounded-full bg-green-400 opacity-75"
											></span>
											<span class="relative inline-flex size-1.5 rounded-full bg-green-500"></span>
										</span>
									</div>
								{/if}
							</div>
						</td>
						<td class="px-3 py-1.5 min-w-[5rem] w-20">
							<button
								class="-ml-1.25 inline-flex items-center rounded-xs px-1.25 py-px text-xs font-normal leading-4 capitalize transition {roleClass(
									user.role
								)}"
								on:click={() => {
									selectedUser = user;
									showEditUserModal = !showEditUserModal;
								}}
							>
								<span class="sr-only">{$i18n.t('Change User Role')}</span>
								{$i18n.t(user.role)}
							</button>
						</td>
						<td class=" px-3 py-1.5 max-w-48 truncate"> {user.email} </td>
						<td class="px-3 py-1.5 tabular-nums">{user.group_ids?.length ?? 0}</td>
						{#if $config?.features?.enable_teams}
							<td class="px-3 py-1.5 tabular-nums">{user.team_ids?.length ?? 0}</td>
						{/if}

						<td class=" px-3 py-1.5">
							<Tooltip
								content={new Date(user.last_active_at * 1000).toLocaleString($i18n.language, {
									dateStyle: 'medium',
									timeStyle: 'long'
								})}
							>
								{dayjs(user.last_active_at * 1000)
									.locale($i18n.language)
									.fromNow()}
							</Tooltip>
						</td>

						<td class=" px-3 py-1.5">
							{dayjs(user.created_at * 1000)
								.locale($i18n.language)
								.format('LL')}
						</td>

						<td class="px-3 py-1.5 text-right">
							<div class="flex justify-end w-full">
								<Dropdown closeOnSelect align="end">
									<button
										class="flex rounded-lg p-1 text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
										type="button"
										data-focus-row={user.id}
										aria-label={$i18n.t('More')}
										title={$i18n.t('More')}
									>
										<EllipsisHorizontal className="size-3.5" />
									</button>

									<div slot="content">
										<DropdownMenu className="min-w-[10.625rem] shadow-sm">
											{#if $config.features.enable_admin_chat_access && user.role !== 'admin'}
												<button
													class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
													type="button"
													on:click={() => {
														selectedUser = user;
														showUserChatsModal = true;
													}}
												>
													<ChatBubbles className="size-3.5" />
													{$i18n.t('Chats')}
												</button>
											{/if}

											{#if user.role !== 'admin'}
												<button
													class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
													type="button"
													on:click={() => {
														selectedUser = user;
														showUserPreviewModal = true;
													}}
												>
													<Eye className="size-3.5" />
													{$i18n.t('Preview Access')}
												</button>
											{/if}

											<button
												class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
												type="button"
												on:click={() => {
													selectedUser = user;
													showEditUserModal = true;
												}}
											>
												<EditPencil className="size-3.5" />
												{$i18n.t('Edit User')}
											</button>

											{#if user.role !== 'admin'}
												<button
													class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
													type="button"
													on:click={() => {
														selectedUser = user;
														showDeleteConfirmDialog = true;
													}}
												>
													<Trash className="size-3.5" />
													{$i18n.t('Delete User')}
												</button>
											{/if}
										</DropdownMenu>
									</div>
								</Dropdown>
							</div>
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>

	<div class=" text-base-500 text-xs mt-1.5 text-right">
		ⓘ {$i18n.t("Click on the user role button to change a user's role.")}
	</div>

	{#if total > 30}
		<Pagination bind:page count={total} perPage={30} />
	{/if}
{/if}

{#if !$config?.license_metadata}
	{#if total > 50}
		<!-- LICENSE covers the Open WebUI branding narrative here.
		Do not alter, remove, obscure, or replace it except as LICENSE permits:
		https://docs.openwebui.com/license. -->
		<div class="mt-3 mb-3 pb-1 text-base-700 dark:text-base-300">
			<div class="max-w-3xl text-xs leading-5">
				<div class="text-base-900 dark:text-base-100">
					<!-- LICENSE covers this Open WebUI wordmark.
					Do not alter, remove, obscure, or replace it except as LICENSE permits:
					https://docs.openwebui.com/license. -->
					{$i18n.t('Running Open WebUI for a team?')}
				</div>
				<div class="mt-2 space-y-2">
					<p>
						<!-- LICENSE covers this Open WebUI branding copy.
						Do not alter, remove, obscure, or replace it except as LICENSE permits:
						https://docs.openwebui.com/license. -->
						{$i18n.t(
							'You have more than 50 users, which often means this workspace is supporting organizational use. Open WebUI is free to use as-is, with no restrictions or hidden limits, and we want to keep it that way.'
						)}
					</p>
					<p class="text-base-500 dark:text-base-400">
						<!-- LICENSE covers this Open WebUI branding copy.
						Do not alter, remove, obscure, or replace it except as LICENSE permits:
						https://docs.openwebui.com/license. -->
						{$i18n.t(
							'By supporting the project through sponsorship or an enterprise license, you help us stay independent, ship new features faster, improve stability, and grow Open WebUI for the long haul.'
						)}
					</p>
					<p class="text-base-500 dark:text-base-400">
						{$i18n.t(
							'Enterprise licenses also include dedicated support, customization options, and more, at a fraction of the cost of building and maintaining this stack internally.'
						)}
					</p>
				</div>

				<div class="mt-2 flex items-center gap-3">
					<a
						class="text-xs text-base-700 underline transition hover:text-base-900 dark:text-base-300 dark:hover:text-base-100"
						href="https://docs.openwebui.com/enterprise"
						target="_blank"
						rel="noreferrer"
					>
						{$i18n.t('Enterprise licensing')}
					</a>
					<a
						class="text-xs text-base-500 underline transition hover:text-base-900 dark:text-base-500 dark:hover:text-base-100"
						href="https://github.com/sponsors/open-webui"
						target="_blank"
						rel="noreferrer"
					>
						{$i18n.t('Sponsor on GitHub')}
					</a>
				</div>
			</div>
		</div>
	{/if}
{/if}

{#if selectedUser}
	<UserPreviewModal
		bind:show={showUserPreviewModal}
		userId={selectedUser.id}
		userName={selectedUser.name}
	/>
{/if}
