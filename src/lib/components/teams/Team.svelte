<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';

	import { config, mobile, showSidebar, showTabs, teams, user, WEBUI_NAME } from '$lib/stores';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { createNewFolder, updateFolderAccessById } from '$lib/apis/folders';
	import {
		archiveTeamById,
		deleteTeamById,
		getTeamById,
		getTeamItems,
		getTeamMembers,
		getTeams,
		joinTeamById,
		removeTeamMembers,
		restoreTeamById,
		setTeamMemberRole,
		updateTeamById,
		type Team,
		type TeamItem,
		type TeamItems,
		type TeamItemType,
		type TeamPin,
		type TeamMember,
		type TeamRole
	} from '$lib/apis/teams';

	import PageTitle from '$lib/components/common/PageTitle.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import EmojiPicker from '$lib/components/common/EmojiPicker.svelte';
	import Pagination from '$lib/components/common/Pagination.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import FolderModal from '$lib/components/layout/Sidebar/Folders/FolderModal.svelte';
	// Iconoir icons only.
	import SidebarIcon from '$lib/components/icons/Sidebar.svelte';
	import SplitPanel from '$lib/components/icons/SplitPanel.svelte';
	import XMark from '$lib/components/layout/Sidebar/icons/XMark.svelte';
	import MoreHorizontal from '$lib/components/layout/Sidebar/icons/MoreHorizontal.svelte';
	import Plus from '$lib/components/layout/Sidebar/icons/Plus.svelte';
	import Search from '$lib/components/layout/Sidebar/icons/Search.svelte';
	import ChevronRight from '$lib/components/layout/Sidebar/icons/ChevronRight.svelte';
	import Group from '$lib/components/icons/Group.svelte';
	import SettingsAlt from '$lib/components/icons/SettingsAlt.svelte';
	import TeamIcon from './TeamIcon.svelte';
	import TeamMenu from './TeamMenu.svelte';
	import TeamModal from './TeamModal.svelte';
	import AddTeamMembersModal from './AddTeamMembersModal.svelte';
	import TeamItemIcon from './TeamItemIcon.svelte';
	import TeamPinPicker from './TeamPinPicker.svelte';
	import { withListFocus } from '$lib/utils/listFocus';

	const i18n = getContext<any>('i18n');
	export let id: string;
	// The tab bar is showing, so the page leaves the Navbar's row to it.
	export let tabbed = false;

	// Tabs, opened by ?tab= from the sidebar's team links.
	type Tab = 'overview' | 'members';
	$: tab = ($page.url.searchParams.get('tab') === 'members' ? 'members' : 'overview') as Tab;
	// Overview lists what's shared with the team by kind: folders, then the Workspace page's order.
	const sharedKinds: { kind: TeamItemType; label: string }[] = [
		{ kind: 'folder', label: 'Folders' },
		{ kind: 'model', label: 'Models' },
		{ kind: 'knowledge', label: 'Knowledge' },
		{ kind: 'prompt', label: 'Prompts' },
		{ kind: 'skill', label: 'Skills' },
		{ kind: 'tool', label: 'Tools' }
	];

	let team: Team | null = null;
	let items: TeamItems | null = null;
	let members: TeamMember[] | null = null;
	let membersTotal = 0;
	let membersPage = 1;

	// Members has a search; it clears when the tab changes.
	let query = '';
	let searchInput: HTMLInputElement;
	let queriedTab: Tab | null = null;
	$: if (tab !== queriedTab) {
		queriedTab = tab;
		query = '';
		membersPage = 1;
	}
	let searchTimer: ReturnType<typeof setTimeout>;
	onDestroy(() => clearTimeout(searchTimer));
	let notFound = false;

	let showEditModal = false;
	let showFolderModal = false;
	let showAddMembers = false;
	let showDeleteConfirm = false;
	let showLeaveConfirm = false;
	let showPinPicker = false;
	let listElement: HTMLElement;

	$: isOwner = team?.role === 'owner' || $user?.role === 'admin';
	// An archived team is read-only: only unarchiving and deleting are offered.
	$: archived = !!team?.archived_at;
	$: canEdit = isOwner && !archived;
	// Someone who can see a public team without being in it gets its name, description, members and Join.
	$: visitor = !!team && !team.role && $user?.role !== 'admin';
	// What owners opened to all members in Edit Team → Permissions; unset means owners only.
	$: permissions = team?.permissions ?? {};
	$: canManageTeam = canEdit || (!archived && !!team?.role && permissions.manage_team === 'member');
	$: canPin = canEdit || (!archived && !!team?.role && permissions.manage_pins === 'member');
	$: canManageMembers =
		canEdit || (!archived && !!team?.role && permissions.manage_members === 'member');
	$: canShareFolders =
		!archived &&
		!visitor &&
		($config?.features?.enable_folders ?? false) &&
		($user?.role === 'admin' ||
			(($user?.permissions?.features?.folders ?? true) &&
				($user?.permissions?.sharing?.folders ?? false) &&
				($user?.permissions?.access_grants?.allow_teams ?? true)));

	// Folded Overview groups are remembered per team, as the folder page remembers its own.
	const COLLAPSED = 'team-overview-collapsed';
	let collapsed: Record<string, Record<string, boolean>> = (() => {
		try {
			return JSON.parse(localStorage.getItem(COLLAPSED) ?? '{}') ?? {};
		} catch {
			return {};
		}
	})();
	$: folded = collapsed[id] ?? {};
	const toggleCollapsed = (group: string) => {
		const { [group]: wasFolded, ...rest } = collapsed[id] ?? {};
		const next = wasFolded ? rest : { ...rest, [group]: true };
		const { [id]: _, ...others } = collapsed;
		collapsed = Object.keys(next).length ? { ...others, [id]: next } : others;
		try {
			localStorage.setItem(COLLAPSED, JSON.stringify(collapsed));
		} catch {
			/* Storage is optional. */
		}
	};
	$: sharedGroups = sharedKinds.filter(({ kind }) => (items?.[kind].length ?? 0) > 0);
	$: overviewEmpty = items !== null && sharedGroups.length === 0 && !items.team.length;
	$: activeMembers = (members ?? []).filter((member) => !member.archived_at);

	const load = async (teamId: string) => {
		notFound = false;
		if (team?.id !== teamId) {
			members = null;
			membersPage = 1;
		}
		const res = await getTeamById(getAccessToken(), teamId).catch(() => null);
		if (!res) {
			team = null;
			notFound = true;
			return;
		}
		team = res;
		items =
			res.role || $user?.role === 'admin'
				? await getTeamItems(getAccessToken(), teamId).catch((error) => {
						toast.error(`${error}`);
						return null;
					})
				: null;
	};

	const loadMembers = async () => {
		const res = await getTeamMembers(getAccessToken(), id, query.trim(), membersPage).catch(
			(error) => {
				toast.error(`${error}`);
				return null;
			}
		);
		if (res) {
			members = res.items;
			membersTotal = res.total;
		}
	};

	$: load(id);
	// Overview shows the first members' avatars; Members lists them.
	$: if (team && (tab === 'members' || tab === 'overview') && membersPage) loadMembers();

	// An edit saved elsewhere (the sidebar's ⋯ → Edit) reaches the open page through the store.
	$: storedTeam = $teams.find((item) => item.id === id);
	$: if (team && storedTeam && storedTeam.updated_at > team.updated_at)
		team = { ...team, ...storedTeam };

	const setTeam = (next: Team) => {
		team = next;
		teams.update((list) => list.map((item) => (item.id === next.id ? next : item)));
	};

	const run = async <T,>(action: () => Promise<T>) =>
		action().catch((error) => {
			toast.error(`${error}`);
			return null;
		});

	const saveIcon = async (icon: string | null) => {
		if (!team) return;
		const res = await run(() =>
			updateTeamById(getAccessToken(), team!.id, {
				name: team!.name,
				description: team!.description,
				meta: { icon }
			})
		);
		if (res) setTeam(res);
	};

	// Owners' pins live in the team's settings; saving reloads what /items resolves from them.
	const savePins = async (pins: TeamPin[]) => {
		if (!team) return;
		const res = await run(() =>
			updateTeamById(getAccessToken(), team!.id, {
				name: team!.name,
				description: team!.description,
				data: { pinned: pins }
			})
		);
		if (res) {
			setTeam(res);
			await load(id);
		}
	};

	const setArchived = async (archive: boolean) => {
		const res = await run(() =>
			archive ? archiveTeamById(getAccessToken(), id) : restoreTeamById(getAccessToken(), id)
		);
		if (res) setTeam(res);
	};

	const changeMembers = async (action: () => Promise<Team>) => {
		await run(action);
		await Promise.all([loadMembers(), load(id)]);
	};

	const joinHandler = async () => {
		if (!team) return;
		const res = await run(() => joinTeamById(getAccessToken(), team!.id));
		if (!res) return;
		// Joining also joins the teams above, so reload the user's teams rather than adding one.
		const active = await getTeams(getAccessToken()).catch(() => null);
		if (active) teams.update((list) => [...active, ...list.filter((item) => item.archived_at)]);
		await load(id);
	};

	const leaveHandler = async () => {
		if (!team || !$user) return;
		const res = await run(() => removeTeamMembers(getAccessToken(), team!.id, [$user!.id]));
		if (res) {
			teams.update((list) => list.filter((item) => item.id !== team?.id));
			goto('/');
		}
	};

	const deleteHandler = async () => {
		if (!team) return;
		const res = await run(() => deleteTeamById(getAccessToken(), team!.id));
		if (res) {
			teams.update((list) => list.filter((item) => item.id !== team?.id));
			goto('/');
		}
	};

	// Creates a folder shared with the team, with edit access and chats that members can continue.
	const createFolder = async ({ name, data, meta }: any) => {
		name = name?.trim();
		if (!name || !team) return toast.error($i18n.t('Folder name cannot be empty.'));
		const teamId = team.id;
		const folder = await run(() => createNewFolder(getAccessToken(), { name, data, meta }));
		if (!folder) return null;
		const shared = await run(() =>
			updateFolderAccessById(
				getAccessToken(),
				folder.id,
				['read', 'write'].map((permission) => ({
					principal_type: 'team',
					principal_id: teamId,
					permission
				})),
				'continue'
			)
		);
		showFolderModal = false;
		if (shared) goto(`/folders/${folder.id}`);
		return folder;
	};

	const tabHref = (next: Tab) => `/teams/${id}${next === 'overview' ? '' : `?tab=${next}`}`;

	const itemHref = (type: TeamItemType, item: TeamItem) =>
		({
			folder: `/folders/${item.id}`,
			model: `/?model=${encodeURIComponent(item.id)}`,
			knowledge: `/workspace/knowledge/${item.id}`,
			prompt: `/workspace/prompts/${item.id}`,
			tool: `/workspace/tools/edit?id=${encodeURIComponent(item.id)}`,
			skill: `/workspace/skills/edit?id=${encodeURIComponent(item.id)}`
		})[type];

	const tabClass = (active: boolean) =>
		`min-w-fit px-1 text-sm inline-flex items-center gap-1 transition select-none ${
			active
				? 'text-base-900 dark:text-base-100'
				: 'text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'
		}`;
	// Overview, per the dial-in brief: Linear's team home at our sizes.
	const overviewRow =
		'group -mx-2 flex min-h-8 items-center gap-2 rounded-xl px-2 py-[0.375rem] text-start text-[0.8125rem] leading-5 text-base-800 transition-colors hover:text-base-1000 dark:text-base-200 dark:hover:text-base-0';
	// Rows under an Overview group start at the description's edge.
	const groupRow =
		'group flex min-h-8 items-center gap-2 py-[0.375rem] text-start text-[0.8125rem] leading-5 text-base-800 transition-colors hover:text-base-1000 dark:text-base-200 dark:hover:text-base-0';
	const railLabel = 'mb-1.5 text-[0.6875rem] text-base-400 dark:text-base-500';
	// Members is a full-width list page: the Notes rows and the Workspace lists' toolbar.
	const listRow =
		'group flex min-h-8 w-full items-center gap-2 rounded-xl px-2 py-[0.375rem] text-start transition hover:bg-base-50 dark:hover:bg-base-900';
	const listName = 'min-w-0 truncate text-[0.8125rem] leading-5 text-base-800 dark:text-base-200';
	const listMeta = 'shrink-0 text-[0.6875rem] leading-5 text-base-400 dark:text-base-500';
	// The round + from SplitCreateButton, drawn with the Iconoir plus.
	const createButton =
		'focus-ring relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0';
	const quietButton =
		'flex h-6 w-6 shrink-0 items-center justify-center rounded-lg text-base-400 transition-colors duration-75 hover:text-base-700 dark:text-base-600 dark:hover:text-base-300';
</script>

<!-- The Workspace lists' toolbar: search on the left, the round + on the right. -->
{#snippet toolbar(
	placeholder: string,
	onSearch: () => void,
	onCreate: (() => void) | null,
	createLabel: string
)}
	<div class="flex h-8 w-full items-center gap-2">
		<div class="flex min-w-0 flex-1 items-center">
			<div class="me-3 ms-1 self-center"><Search className="size-3.5" /></div>
			<input
				bind:this={searchInput}
				class="w-full rounded-e-xl bg-transparent py-1 text-sm outline-hidden"
				bind:value={query}
				aria-label={placeholder}
				{placeholder}
				maxlength="500"
				on:input={onSearch}
			/>
			{#if query}
				<div class="translate-y-[0.5px] self-center rounded-s-xl bg-transparent ps-1.5">
					<button
						class="rounded-full px-0 py-0.5 text-base-500 transition hover:text-base-900 dark:text-base-400 dark:hover:text-base-100"
						aria-label={$i18n.t('Clear search')}
						on:click={() => {
							query = '';
							onSearch();
							searchInput?.focus();
						}}
					>
						<XMark className="size-3" strokeWidth="2" />
					</button>
				</div>
			{/if}
		</div>
		{#if onCreate}
			<button
				class={createButton}
				type="button"
				aria-label={createLabel}
				title={createLabel}
				data-focus-fallback
				on:click={onCreate}
			>
				<Plus className="size-3.5" strokeWidth="2" />
			</button>
		{/if}
	</div>
{/snippet}

<!-- Empty and no-results states, centred in the page like the Notes list's. -->
{#snippet listState(title: string, description: string)}
	<div class="flex min-h-[calc(100dvh-13rem)] w-full flex-col items-center justify-center">
		<div class="max-w-sm text-center text-base-900 dark:text-base-100">
			<div class="mb-1.5 text-sm">{title}</div>
			<div class="text-xs leading-5 text-base-500">{description}</div>
		</div>
	</div>
{/snippet}

<!-- An Overview group heading, the sidebar's Section heading: a muted label whose chevron shows on hover. -->
{#snippet groupHeader(group: string, label: string, onAdd: (() => void) | null)}
	<div class="flex h-6 items-center justify-between">
		<h3 class="flex h-full">
			<button
				type="button"
				class="group flex h-full items-center gap-1 text-xs text-base-400 transition-colors duration-100 hover:text-base-500 dark:text-base-500 dark:hover:text-base-400"
				aria-expanded={!folded[group]}
				on:click={() => toggleCollapsed(group)}
			>
				<span>{label}</span>
				<span
					class="flex opacity-0 transition-all duration-100 group-hover:opacity-100 group-focus-visible:opacity-100"
					style="transform: rotate({folded[group] ? '0deg' : '90deg'})"
				>
					<ChevronRight className="size-[0.6875rem]" />
				</span>
			</button>
		</h3>
		{#if onAdd}
			<button
				type="button"
				class="flex size-6 items-center justify-center rounded-lg text-base-300 transition-colors duration-100 hover:text-base-500 dark:text-base-600 dark:hover:text-base-400"
				aria-label={$i18n.t('Pinned')}
				title={$i18n.t('Pinned')}
				data-focus-fallback
				on:click={onAdd}
			>
				<Plus className="size-3.5" />
			</button>
		{/if}
	</div>
{/snippet}

{#if team}
	<!-- LICENSE covers this Open WebUI browser-title identifier.
		Do not alter, remove, obscure, or replace it except as LICENSE permits:
		https://docs.openwebui.com/license. -->
	<PageTitle title={team.name + ' / ' + $WEBUI_NAME} />

	<TeamModal bind:show={showEditModal} {team} onSaved={setTeam} />
	<FolderModal bind:show={showFolderModal} onSubmit={createFolder} />
	{#if items}
		<TeamPinPicker bind:show={showPinPicker} {items} onSave={savePins} />
	{/if}
	<AddTeamMembersModal
		bind:show={showAddMembers}
		teamId={team.id}
		memberIds={(members ?? []).map((member) => member.id)}
		onAdded={() => Promise.all([loadMembers(), load(id)])}
	/>
	<ConfirmDialog
		bind:show={showDeleteConfirm}
		title={$i18n.t('Delete team?')}
		onConfirm={deleteHandler}
	>
		<div class="flex-1 text-sm text-base-700 line-clamp-3 dark:text-base-300">
			{$i18n.t(`Are you sure you want to delete "{{NAME}}"?`, { NAME: team.name })}
		</div>
	</ConfirmDialog>
	<ConfirmDialog
		bind:show={showLeaveConfirm}
		confirmLabel={$i18n.t('Leave')}
		onConfirm={leaveHandler}
	/>
{/if}

<div class="flex h-full w-full max-w-full flex-col">
	{#if notFound}
		<div class="p-4 text-sm">{$i18n.t('Not found')}</div>
	{:else if !team}
		<div class="flex h-full items-center justify-center"><Spinner className="size-4" /></div>
	{:else}
		<!-- Without the tab bar, the chat Navbar's top row comes first, as above a folder: the sidebar toggle and Tabs. -->
		{#if $mobile && !tabbed}
			<div class="flex w-full shrink-0 items-center px-1.5 pt-1.5 pb-1">
				{#if !$showSidebar}
					<Tooltip content={$i18n.t('Open Sidebar')}>
						<button
							id="sidebar-toggle-button"
							class="me-1 flex cursor-pointer rounded-lg text-base-500 transition hover:bg-base-50/40 hover:text-base-700 dark:text-base-400 dark:hover:bg-base-800/40 dark:hover:text-base-200"
							aria-label={$i18n.t('Open Sidebar')}
							type="button"
							on:click={() => showSidebar.set(true)}
						>
							<div class="self-center p-1.5"><SidebarIcon className="size-4" /></div>
						</button>
					</Tooltip>
				{/if}
				{#if $user?.role === 'admin' || ($user?.role === 'user' && ($user.permissions?.chat?.side_chat ?? false))}
					<Tooltip content={$i18n.t('Tabs')} className="ms-auto flex">
						<button
							class="flex size-6 cursor-pointer items-center justify-center rounded-lg text-base-500 transition hover:bg-base-50/40 hover:text-base-700 dark:text-base-400 dark:hover:bg-base-800/40 dark:hover:text-base-200"
							type="button"
							on:click={() => showTabs.set(!$showTabs)}
							aria-label={$i18n.t('Tabs')}
							aria-expanded={!!$showTabs}
						>
							<SplitPanel className="size-4.5" strokeWidth="1" />
						</button>
					</Tooltip>
				{/if}
			</div>
		{/if}
		<!-- The tabs lead the page, as on the Workspace page. -->
		<nav class="flex shrink-0 items-center gap-0.5 px-1.5 pb-0.5 select-none md:gap-1 md:px-2.5">
			<div
				role="tablist"
				aria-label={team.name}
				class="flex min-w-0 items-center gap-0.5 overflow-x-auto py-1 text-sm font-normal scrollbar-none md:gap-1"
			>
				{#each [['overview', 'Overview'], ['members', 'Members']] as const as [key, label] (key)}
					<a
						role="tab"
						aria-selected={tab === key}
						class={tabClass(tab === key)}
						href={tabHref(key)}>{$i18n.t(label)}</a
					>
				{/each}
			</div>
		</nav>

		<!-- Full width, like the automation page and the Workspace lists. -->
		<div class="min-h-0 flex-1 overflow-y-auto scrollbar-hover">
			<div bind:this={listElement} class="w-full px-2.5 pb-12 text-sm md:px-3.5">
				{#if tab === 'members'}
					{@render toolbar(
						$i18n.t('Search Members'),
						() => {
							clearTimeout(searchTimer);
							searchTimer = setTimeout(() => {
								membersPage = 1;
								loadMembers();
							}, 300);
						},
						canManageMembers ? () => (showAddMembers = true) : null,
						$i18n.t('Add Members')
					)}
					{#if members === null}
						<div class="my-10 flex justify-center"><Spinner className="size-4" /></div>
					{:else if members.length === 0}
						{@render listState(
							$i18n.t('No results found'),
							$i18n.t('Try adjusting your search or filter to find what you are looking for.')
						)}
					{:else}
						<!-- Columns like the Notes list header. -->
						<div
							class="mt-1 flex w-full items-center gap-2 px-2 pb-2 text-xs text-base-400 dark:text-base-600"
						>
							<div class="min-w-0 flex-1">{$i18n.t('Name')}</div>
							<div class="hidden w-64 shrink-0 md:block">{$i18n.t('Email')}</div>
							<div class="w-28 shrink-0">{$i18n.t('Role')}</div>
							{#if canManageMembers}<div class="w-5 shrink-0"></div>{/if}
						</div>
						<ul class="flex flex-col gap-y-0.5" aria-label={$i18n.t('Members')}>
							{#each members as member (member.id)}
								<li class={listRow}>
									<div class="flex min-w-0 flex-1 items-center gap-2">
										<img
											class="size-5 shrink-0 rounded-full object-cover"
											src={`${WEBUI_API_BASE_URL}/users/${member.id}/profile/image`}
											alt=""
										/>
										<span class={listName}>{member.name}</span>
										{#if member.id === $user?.id}
											<span class={listMeta}>{$i18n.t('You')}</span>
										{/if}
										{#if member.archived_at}
											<span class={listMeta}>{$i18n.t('Archived')}</span>
										{/if}
									</div>
									<div class="hidden w-64 shrink-0 truncate md:block {listMeta}">
										{member.email}
									</div>
									<div class="w-28 shrink-0">
										{#if canEdit}
											<SettingsSelect
												ariaLabel={$i18n.t('Role')}
												value={member.role}
												on:change={(e) =>
													changeMembers(() =>
														setTeamMemberRole(
															getAccessToken(),
															id,
															[member.id],
															(e.target as HTMLSelectElement).value as TeamRole
														)
													)}
											>
												<option value="member">{$i18n.t('Member')}</option>
												<option value="owner">{$i18n.t('Owner')}</option>
											</SettingsSelect>
										{:else}
											<span class="text-xs text-base-600 dark:text-base-300"
												>{member.role === 'owner' ? $i18n.t('Owner') : $i18n.t('Member')}</span
											>
										{/if}
									</div>
									{#if canManageMembers && (canEdit || member.role !== 'owner')}
										<button
											type="button"
											class="flex size-5 shrink-0 items-center justify-center rounded-full text-base-400 opacity-0 transition group-hover:opacity-100 hover:text-base-700 focus:opacity-100 dark:text-base-500 dark:hover:text-base-200"
											aria-label={$i18n.t('Remove {{name}}', { name: member.name })}
											title={$i18n.t('Remove')}
											data-focus-row={member.id}
											on:click={() =>
												withListFocus(listElement, member.id, () =>
													changeMembers(() =>
														removeTeamMembers(getAccessToken(), id, [member.id])
													)
												)}><XMark className="size-3.5" /></button
										>
									{:else if canManageMembers}
										<div class="w-5 shrink-0"></div>
									{/if}
								</li>
							{/each}
						</ul>
						{#if membersTotal > 30}
							<Pagination bind:page={membersPage} count={membersTotal} perPage={30} />
						{/if}
					{/if}
				{:else if items === null && !visitor}
					<div class="my-10 flex justify-center"><Spinner className="size-4" /></div>
				{:else}
					<!-- Overview: Linear's team home at our sizes (artifacts/research/dial-in/team-overview/brief.md), full width like the Members tab. -->
					<div class="grid w-full gap-7 pt-1 md:grid-cols-[minmax(0,1fr)_16rem]">
						<div class="min-w-0">
							<div class="flex items-center gap-3">
								{#if canManageTeam}
									<EmojiPicker side="bottom" selected={team.meta?.icon || null} onSubmit={saveIcon}>
										<button
											type="button"
											class="flex size-[1.875rem] shrink-0 items-center justify-center rounded-lg bg-base-1000/[0.035] text-base-500 transition-colors hover:text-base-700 dark:bg-base-0/[0.06] dark:text-base-400 dark:hover:text-base-200"
											aria-label={$i18n.t('Change team icon')}
											title={$i18n.t('Change team icon')}
										>
											<TeamIcon {team} className="size-[0.9375rem]" />
										</button>
									</EmojiPicker>
								{:else}
									<span
										class="flex size-[1.875rem] shrink-0 items-center justify-center rounded-lg bg-base-1000/[0.035] text-base-500 dark:bg-base-0/[0.06] dark:text-base-400"
										><TeamIcon {team} className="size-[0.9375rem]" /></span
									>
								{/if}
								<h2 class="min-w-0 truncate text-xl font-medium text-base-900 dark:text-base-0">
									{team.name}
								</h2>
								<TeamMenu
									onNewFolder={canShareFolders ? () => (showFolderModal = true) : null}
									onEdit={canManageTeam ? () => (showEditModal = true) : null}
									onArchive={canEdit ? () => setArchived(true) : null}
									onUnarchive={isOwner && archived ? () => setArchived(false) : null}
									onLeave={team.role && !archived ? () => (showLeaveConfirm = true) : null}
									onDelete={isOwner ? () => (showDeleteConfirm = true) : null}
								>
									<div class={quietButton}><MoreHorizontal className="size-3.5" /></div>
								</TeamMenu>
								{#if visitor && !archived}
									<button
										type="button"
										class="ms-auto flex h-7 shrink-0 items-center rounded-lg bg-base-900 px-2.5 text-xs text-base-0 transition hover:bg-base-1000 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
										on:click={joinHandler}>{$i18n.t('Join')}</button
									>
								{/if}
							</div>
							{#if team.description?.trim()}
								<p
									class="mt-3 text-[0.8125rem] leading-relaxed whitespace-pre-line text-base-600 dark:text-base-300"
								>
									{team.description.trim()}
								</p>
							{/if}
							{#if archived}
								<p
									class="mt-2 flex items-center gap-2 text-[0.8125rem] text-base-500 dark:text-base-400"
								>
									{$i18n.t('This team is archived.')}
									{#if isOwner}
										<button
											type="button"
											class="underline-offset-2 transition hover:text-base-700 hover:underline dark:hover:text-base-300"
											on:click={() => setArchived(false)}>{$i18n.t('Unarchive')}</button
										>
									{/if}
								</p>
							{/if}

							{#if visitor}
								<p class="mt-5 text-[0.8125rem] text-base-500 dark:text-base-400">
									{$i18n.t("Join the team to see what's shared with it.")}
								</p>
							{:else if items}
								<div class="mt-5 flex flex-col gap-4">
									{#if items.pinned.length || canPin}
										<section>
											{@render groupHeader(
												'pinned',
												$i18n.t('Pinned'),
												canPin ? () => (showPinPicker = true) : null
											)}
											{#if !folded.pinned}
												{#if items.pinned.length}
													<ul class="py-0.5">
														{#each items.pinned as pin (`${pin.type}:${pin.id}`)}
															<li class={groupRow}>
																<a
																	href={itemHref(pin.type, pin)}
																	class="flex min-w-0 flex-1 items-center gap-2"
																>
																	<TeamItemIcon type={pin.type} item={pin} />
																	<span class="min-w-0 truncate">{pin.name}</span>
																</a>
																{#if canPin}
																	<button
																		type="button"
																		class="flex size-5 shrink-0 items-center justify-center rounded-full text-base-400 opacity-0 transition group-hover:opacity-100 hover:text-base-700 focus:opacity-100 dark:text-base-500 dark:hover:text-base-200"
																		aria-label={$i18n.t('Remove {{name}}', { name: pin.name })}
																		title={$i18n.t('Remove')}
																		data-focus-row={`${pin.type}:${pin.id}`}
																		on:click={() =>
																			withListFocus(listElement, `${pin.type}:${pin.id}`, () =>
																				savePins(
																					items!.pinned
																						.filter(
																							(other) =>
																								!(other.type === pin.type && other.id === pin.id)
																						)
																						.map(({ type, id }) => ({ type, id }))
																				)
																			)}><XMark className="size-3.5" /></button
																	>
																{/if}
															</li>
														{/each}
													</ul>
												{:else}
													<p class="py-1.5 text-[0.8125rem] text-base-500 dark:text-base-400">
														{$i18n.t('Pin what your team uses most.')}
													</p>
												{/if}
											{/if}
										</section>
									{/if}

									<!-- Everything else shared with the team, by kind. -->
									{#each sharedGroups as { kind, label } (kind)}
										<section>
											{@render groupHeader(kind, $i18n.t(label), null)}
											{#if !folded[kind]}
												<ul class="py-0.5">
													{#each items[kind] as item (item.id)}
														<li>
															<a href={itemHref(kind, item)} class={groupRow}>
																<TeamItemIcon type={kind} {item} />
																<span class="min-w-0 flex-1 truncate">{item.name}</span>
																{#if item.command}
																	<span
																		class="shrink-0 text-[0.6875rem] text-base-400 dark:text-base-500"
																		>/{item.command.replace(/^\//, '')}</span
																	>
																{/if}
															</a>
														</li>
													{/each}
												</ul>
											{/if}
										</section>
									{/each}
								</div>

								{#if overviewEmpty && !canPin}
									<p class="mt-5 text-[0.8125rem] text-base-500 dark:text-base-400">
										{$i18n.t('Items shared with the team will appear here.')}
									</p>
								{/if}
							{/if}
						</div>

						<!-- Borderless rail: Members, Go to, Sub-teams. -->
						<aside class="flex flex-col gap-5">
							<div>
								<div class={railLabel}>{$i18n.t('Members')}</div>
								<a href={tabHref('members')} class={overviewRow}>
									{#if activeMembers.length > 0}
										<span class="flex -space-x-1.5">
											{#each activeMembers.slice(0, 5) as member (member.id)}
												<img
													class="size-5 rounded-full object-cover ring-2 ring-base-0 dark:ring-base-900"
													src={`${WEBUI_API_BASE_URL}/users/${member.id}/profile/image`}
													alt=""
												/>
											{/each}
										</span>
									{/if}
									<span class="text-base-500 dark:text-base-400">{team.member_count}</span>
								</a>
								{#if canManageMembers}
									<button
										type="button"
										class="{overviewRow} w-full"
										on:click={() => (showAddMembers = true)}
									>
										<span
											class="flex size-4 shrink-0 items-center justify-center text-base-400 dark:text-base-500"
											><Plus className="size-3.5" /></span
										>
										{$i18n.t('Add Members')}
									</button>
								{/if}
							</div>

							<div>
								<div class={railLabel}>{$i18n.t('Go to')}</div>
								<a href={tabHref('members')} class={overviewRow}>
									<span
										class="flex size-4 shrink-0 items-center justify-center text-base-400 dark:text-base-500"
										><Group className="size-3.5" /></span
									>
									{$i18n.t('Members')}
								</a>
								{#if canManageTeam}
									<button
										type="button"
										class="{overviewRow} w-full"
										on:click={() => (showEditModal = true)}
									>
										<span
											class="flex size-4 shrink-0 items-center justify-center text-base-400 dark:text-base-500"
											><SettingsAlt className="size-3.5" /></span
										>
										{$i18n.t('Edit Team')}
									</button>
								{/if}
							</div>

							{#if items?.team.length}
								<div>
									<div class={railLabel}>{$i18n.t('Sub-teams')}</div>
									{#each items.team as subTeam (subTeam.id)}
										<a href="/teams/{subTeam.id}" class={overviewRow}>
											<span
												class="flex size-4 shrink-0 items-center justify-center text-base-400 dark:text-base-500"
												><TeamIcon team={subTeam} className="size-3.5" /></span
											>
											<span class="min-w-0 truncate">{subTeam.name}</span>
										</a>
									{/each}
								</div>
							{/if}
						</aside>
					</div>
				{/if}
			</div>
		</div>
	{/if}
</div>
