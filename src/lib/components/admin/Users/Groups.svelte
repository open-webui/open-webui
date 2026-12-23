<script context="module">
	/** @typedef {{ id: string, name: string, parent_group_id?: string | null, path: string, ancestor_ids: string[], data?: { config?: { default_models?: string[] | null } } }} GroupListItem */
</script>

<script>
	import { getAccessToken } from '$lib/stores/session';
	import { withListFocus } from '$lib/utils/listFocus';
	import { toast } from 'svelte-sonner';
	import { onMount, getContext } from 'svelte';

	// Opens this group's editor on load (settings address /settings/admin/groups/<id>).
	export let openGroupId = '';
	import { goto } from '$app/navigation';

	import { adminGroupCount, user } from '$lib/stores';

	import EditGroupModal from './Groups/EditGroupModal.svelte';
	import SponsorNotice from './SponsorNotice.svelte';
	import GroupItem from './Groups/GroupItem.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import AdjustmentsHorizontal from '$lib/components/icons/AdjustmentsHorizontal.svelte';
	import FilterMenu from '$lib/components/workspace/common/FilterMenu.svelte';
	import FileNavIcon from '$lib/components/chat/FileNav/Icon.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import { createNewGroup, getGroups, updateGroupById } from '$lib/apis/groups';
	import { getUserDefaultPermissions, updateUserDefaultPermissions } from '$lib/apis/users';

	/** @type {import('svelte/store').Writable<import('i18next').i18n>} */
	const i18n = getContext('i18n');

	let loaded = false;

	/** @type {any[]} */
	let groups = [];

	let query = '';
	// Ordering is a personal preference, like the Notes page's.
	let sortKey = localStorage?.groupSortKey === 'members' ? 'members' : 'name';
	let sortDirection =
		localStorage?.groupSortDirection === 'asc' || localStorage?.groupSortDirection === 'desc'
			? localStorage.groupSortDirection
			: sortKey === 'members'
				? 'desc'
				: 'asc';
	$: if (loaded) {
		localStorage.groupSortKey = sortKey;
		localStorage.groupSortDirection = sortDirection;
	}
	/** @type {HTMLInputElement} */
	let searchInputElement;
	let filters = { permissions: '', members: '', parent: '', models: '', share: '' };
	$: searching = !!query || Object.values(filters).some(Boolean);
	$: matches = (/** @type {any} */ group) =>
		group.path.toLowerCase().includes(query.toLowerCase()) &&
		(!filters.permissions ||
			(Object.keys(group.permissions ?? {}).length > 0 ? 'custom' : 'default') ===
				filters.permissions) &&
		(!filters.members || ((group.member_count ?? 0) > 0 ? 'some' : 'empty') === filters.members) &&
		(!filters.parent ||
			(filters.parent === 'none'
				? !group.parent_group_id
				: group.ancestor_ids.includes(filters.parent))) &&
		(!filters.models ||
			(group.data?.config?.default_models?.length ? 'custom' : 'inherit') === filters.models) &&
		(!filters.share || String(group.data?.config?.share ?? 'members') === filters.share);
	/** @param {keyof typeof filters} key */
	const setFilter = (key) => (/** @type {string} */ value) =>
		(filters = { ...filters, [key]: value });
	let collapsed = new Set();
	/** @type {any} */
	let draggedGroup = null;
	let dropTarget = '';
	let moving = false;

	const iconButton =
		'relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0';

	/** @type {any[]} */
	let filteredGroups = [];
	/** @type {Record<string, any>} */
	let groupItems = {};
	/** @type {HTMLElement} */
	let listElement;
	/** @type {Map<string | null, any[]>} */
	let children = new Map();
	$: {
		children = new Map();
		for (const group of groups) {
			const parent = group.parent_group_id ?? null;
			children.set(parent, [...(children.get(parent) ?? []), group]);
		}
		const direction = sortDirection === 'asc' ? 1 : -1;
		for (const siblings of children.values()) {
			siblings.sort(
				(a, b) =>
					direction *
					(sortKey === 'members'
						? (a.member_count ?? 0) - (b.member_count ?? 0) || a.name.localeCompare(b.name)
						: a.name.localeCompare(b.name))
			);
		}
		const matching = new Set();
		for (const group of groups) {
			if (matches(group)) {
				matching.add(group.id);
				for (const id of group.ancestor_ids) matching.add(id);
			}
		}
		const visible = [];
		const pending = [...(children.get(null) ?? [])].reverse();
		while (pending.length) {
			const group = pending.pop();
			if (!matching.has(group.id)) continue;
			visible.push(group);
			if (searching || !collapsed.has(group.id)) {
				pending.push(...[...(children.get(group.id) ?? [])].reverse());
			}
		}
		filteredGroups = visible;
	}

	/** @param {string | null} parentId */
	const canDrop = (parentId) => {
		const parent = groups.find((group) => group.id === parentId);
		return (
			draggedGroup &&
			!moving &&
			(draggedGroup.parent_group_id ?? null) !== parentId &&
			draggedGroup.id !== parentId &&
			!parent?.ancestor_ids.includes(draggedGroup.id)
		);
	};

	/** @param {string | null} parentId */
	const moveGroup = async (parentId) => {
		if (!canDrop(parentId)) return;
		const group = draggedGroup;
		draggedGroup = null;
		dropTarget = '';
		moving = true;
		try {
			await updateGroupById(getAccessToken(), group.id, {
				name: group.name,
				description: group.description,
				parent_group_id: parentId
			});
			collapsed.delete(parentId);
			collapsed = new Set(collapsed);
			await setGroups();
			toast.success($i18n.t('Group moved successfully'));
		} catch (error) {
			toast.error(String(error));
		} finally {
			moving = false;
		}
	};

	$: if (loaded) {
		adminGroupCount.set(groups.filter(matches).length);
	}

	/** @type {any} */
	let defaultPermissions = {};

	let showAddGroupModal = false;
	let showDefaultPermissionsModal = false;

	const setGroups = async () => {
		/** @type {any[]} */
		const result = await getGroups(getAccessToken());
		const byId = new Map(result.map((group) => [group.id, group]));
		groups = result.map((group) => {
			const ancestors = [];
			const seen = new Set([group.id]);
			let parent = byId.get(group.parent_group_id);
			while (parent && !seen.has(parent.id)) {
				seen.add(parent.id);
				ancestors.unshift(parent);
				parent = byId.get(parent.parent_group_id);
			}
			return {
				...group,
				path: [...ancestors, group].map((item) => item.name).join(' / '),
				ancestor_ids: ancestors.map((item) => item.id)
			};
		});
	};

	/** @param {any} updatedGroup */
	const updateGroup = (updatedGroup) => {
		groups = groups.map((group) =>
			group.id === updatedGroup.id ? { ...group, ...updatedGroup } : group
		);
	};

	/** @param {any} group */
	const addGroupHandler = async (group) => {
		const res = await createNewGroup(getAccessToken(), group).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			toast.success($i18n.t('Group created successfully'));
			await setGroups();
		}
		return !!res;
	};

	/** @param {any} group */
	const updateDefaultPermissionsHandler = async (group) => {
		console.debug(group.permissions);

		const res = await updateUserDefaultPermissions(getAccessToken(), group.permissions).catch(
			(error) => {
				toast.error(`${error}`);
				return null;
			}
		);

		if (res) {
			toast.success($i18n.t('Default permissions updated successfully'));
			defaultPermissions = await getUserDefaultPermissions(getAccessToken());
		}
		return !!res;
	};

	onMount(async () => {
		if ($user?.role !== 'admin') {
			await goto('/');
			return;
		}

		defaultPermissions = await getUserDefaultPermissions(getAccessToken());
		await setGroups();
		loaded = true;
	});
</script>

{#if loaded}
	{#if showAddGroupModal}
		<EditGroupModal
			bind:show={showAddGroupModal}
			edit={false}
			tabs={['general', 'permissions']}
			permissions={defaultPermissions}
			{groups}
			onSubmit={addGroupHandler}
		/>
	{/if}

	<div bind:this={listElement}>
		<div class="sticky top-0 z-10 bg-base-0 dark:bg-base-900">
			<div class="flex h-8 items-center gap-1">
				<div class="sr-only" aria-live="polite" aria-atomic="true">
					{#if searching}
						{filteredGroups.length === 0
							? $i18n.t('No groups found')
							: filteredGroups.length === 1
								? $i18n.t('1 item')
								: $i18n.t('{{count}} items', { count: filteredGroups.length })}
					{/if}
				</div>
				<label
					class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
				>
					<FileNavIcon name="search" class="size-3.5 shrink-0" />
					<input
						class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
						data-focus-fallback
						bind:this={searchInputElement}
						bind:value={query}
						on:keydown={(event) => {
							if (event.isComposing || event.keyCode === 229) return;
							if (event.key !== 'Escape') return;
							if (query) query = '';
							else searchInputElement.blur();
						}}
						aria-label={$i18n.t('Search Groups')}
						placeholder={$i18n.t('Search Groups')}
					/>
					{#if query}
						<button
							type="button"
							class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
							aria-label={$i18n.t('Clear search')}
							on:click={() => {
								query = '';
								searchInputElement?.focus();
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
								label: $i18n.t('Permissions'),
								value: filters.permissions,
								items: [
									{ value: 'custom', label: $i18n.t('Custom permissions') },
									{ value: 'default', label: $i18n.t('Uses defaults') }
								],
								onChange: setFilter('permissions')
							},
							{
								label: $i18n.t('Members'),
								value: filters.members,
								items: [
									{ value: 'some', label: $i18n.t('Has members') },
									{ value: 'empty', label: $i18n.t('Empty') }
								],
								onChange: setFilter('members')
							},
							...(groups.some((group) => group.parent_group_id)
								? [
										{
											label: $i18n.t('Parent group'),
											value: filters.parent,
											items: [
												{ value: 'none', label: $i18n.t('None') },
												...groups
													.filter((group) => children.has(group.id))
													.map((group) => ({ value: group.id, label: group.path }))
											],
											onChange: setFilter('parent')
										}
									]
								: []),
							{
								label: $i18n.t('Default models'),
								value: filters.models,
								items: [
									{ value: 'custom', label: $i18n.t('Custom') },
									{ value: 'inherit', label: $i18n.t('Inherit') }
								],
								onChange: setFilter('models')
							},
							{
								label: $i18n.t('Sharing'),
								value: filters.share,
								items: [
									{ value: 'false', label: $i18n.t('No one') },
									{ value: 'members', label: $i18n.t('Members') },
									{ value: 'true', label: $i18n.t('Anyone') }
								],
								onChange: setFilter('share')
							}
						]}
					/>

					<Dropdown align="end">
						<button
							type="button"
							class={iconButton}
							aria-label={$i18n.t('Display options')}
							title={$i18n.t('Display options')}
						>
							<AdjustmentsHorizontal className="size-3.75" />
						</button>

						<DropdownMenu slot="content" className="w-48">
							<DropdownSub contentClass="select-none z-50" maxWidth={320} sideOffset={6}>
								<button
									slot="trigger"
									type="button"
									class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] outline-hidden"
								>
									<span class="min-w-0 flex-1 truncate text-start">{$i18n.t('Ordering')}</span>
									<span class="truncate text-base-500 dark:text-base-400"
										>{sortKey === 'members' ? $i18n.t('Members') : $i18n.t('Name')}</span
									>
									<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
								</button>
								{#each [['name', 'Name'], ['members', 'Members']] as [value, label]}
									<button
										type="button"
										role="menuitemradio"
										aria-checked={sortKey === value}
										on:click={() => {
											if (sortKey === value) return;
											sortKey = value;
											sortDirection = value === 'members' ? 'desc' : 'asc';
										}}
									>
										<span class="flex-1 text-start">{$i18n.t(label)}</span>
										{#if sortKey === value}<Check className="size-3! shrink-0" />{/if}
									</button>
								{/each}
								<hr class="border-base-50/30 dark:border-base-800/30" />
								{#each [['asc', 'Ascending'], ['desc', 'Descending']] as [value, label]}
									<button
										type="button"
										role="menuitemradio"
										aria-checked={sortDirection === value}
										on:click={() => (sortDirection = value)}
									>
										<span class="flex-1 text-start">{$i18n.t(label)}</span>
										{#if sortDirection === value}<Check className="size-3! shrink-0" />{/if}
									</button>
								{/each}
							</DropdownSub>
						</DropdownMenu>
					</Dropdown>

					<button
						type="button"
						class={iconButton}
						aria-label={$i18n.t('New Group')}
						title={$i18n.t('New Group')}
						on:click={() => {
							showAddGroupModal = !showAddGroupModal;
						}}
					>
						<Plus className="size-3.5" strokeWidth="2" />
					</button>
				</div>
			</div>
		</div>

		<!-- A table like the user list's: the name (with the tree) and plain columns, no pills. -->
		{#if !searching || filteredGroups.length !== 0}
			<div
				class="max-w-full overflow-x-auto"
				role="region"
				aria-label={$i18n.t('Groups')}
				tabindex="0"
			>
				<table class="w-full table-auto text-start text-sm text-base-500 dark:text-base-400">
					<thead
						class="text-xs text-base-800 uppercase bg-transparent dark:text-base-200 [&_button]:uppercase"
					>
						<tr class="border-b-[1.5px] border-base-50 dark:border-base-850/30">
							<th scope="col" class="px-2.5 py-1.5 font-normal text-start whitespace-nowrap"
								>{$i18n.t('Name')}</th
							>
							<th scope="col" class="px-2.5 py-1.5 font-normal text-start whitespace-nowrap"
								>{$i18n.t('Members')}</th
							>
							<th scope="col" class="px-2.5 py-1.5 font-normal text-start whitespace-nowrap"
								>{$i18n.t('Permissions')}</th
							>
						</tr>
					</thead>
					<tbody aria-label={$i18n.t('Group hierarchy')}>
						{#if !searching}
							<tr
								class="cursor-pointer text-xs transition hover:bg-base-50/60 dark:hover:bg-base-900"
								on:click={() => (showDefaultPermissionsModal = true)}
							>
								<th scope="row" class="py-1.5 font-normal text-start">
									<div class="flex items-center">
										<span class="size-6 shrink-0"></span>
										<button
											type="button"
											class="group flex min-w-0 items-center gap-2 px-1.5 text-start"
											aria-haspopup="dialog"
										>
											<span class="shrink-0 text-base-900 group-hover:underline dark:text-base-0"
												>{$i18n.t('Everyone')}</span
											>
											<span class="hidden min-w-0 truncate sm:block"
												>{$i18n.t('applies to all users with the "user" role')}</span
											>
										</button>
									</div>
								</th>
								<td class="px-2.5 py-1.5"></td>
								<td class="px-2.5 py-1.5 whitespace-nowrap">{$i18n.t('Default permissions')}</td>
							</tr>
						{/if}
						{#each filteredGroups as group (group.id)}
							<tr
								aria-label={group.name}
								class="cursor-pointer text-xs transition {dropTarget === group.id
									? 'bg-base-100/40 dark:bg-base-800/30'
									: 'hover:bg-base-50/60 dark:hover:bg-base-900'} {draggedGroup?.id === group.id
									? 'opacity-40'
									: ''}"
								on:click={() => groupItems[group.id]?.edit()}
								on:dragover={(event) => {
									if (canDrop(group.id)) {
										event.preventDefault();
										if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
										dropTarget = group.id;
									}
								}}
								on:dragleave={(event) => {
									if (
										!(event.relatedTarget instanceof Node) ||
										!event.currentTarget.contains(event.relatedTarget)
									)
										dropTarget = '';
								}}
								on:drop|preventDefault={() => moveGroup(group.id)}
							>
								<th scope="row" class="relative py-1.5 font-normal text-start">
									{#each group.ancestor_ids.slice(0, 8) as ancestorId, depth}
										<span
											aria-hidden="true"
											class="pointer-events-none absolute top-0 bottom-0 border-s border-base-100 dark:border-base-900"
											style:inset-inline-start={`${depth * 20 + 11}px`}
										></span>
									{/each}
									<div
										class="flex items-center"
										style:padding-left={`${Math.min(group.ancestor_ids.length, 8) * 20}px`}
									>
										{#if children.has(group.id)}
											<button
												type="button"
												class="z-10 flex size-6 shrink-0 items-center justify-center rounded-md text-base-500 hover:text-base-900 dark:hover:text-base-100"
												aria-label={collapsed.has(group.id)
													? $i18n.t('Expand {{name}}', { name: group.name })
													: $i18n.t('Collapse {{name}}', { name: group.name })}
												aria-expanded={searching || !collapsed.has(group.id)}
												on:click|stopPropagation={() => {
													collapsed.has(group.id)
														? collapsed.delete(group.id)
														: collapsed.add(group.id);
													collapsed = new Set(collapsed);
												}}
											>
												<div
													class="transition-transform"
													class:rotate-90={searching || !collapsed.has(group.id)}
												>
													<ChevronRight className="size-3.5" />
												</div>
											</button>
										{:else}<span class="size-6 shrink-0"></span>{/if}
										<GroupItem
											bind:this={groupItems[group.id]}
											{group}
											{groups}
											open={group.id === openGroupId}
											onDeleted={() => withListFocus(listElement, group.id, setGroups)}
											{setGroups}
											{updateGroup}
											{defaultPermissions}
											draggable={!moving}
											onDragStart={(event) => {
												if (!event.dataTransfer) return;
												draggedGroup = group;
												event.dataTransfer.effectAllowed = 'move';
												event.dataTransfer.setData('text/plain', group.id);
											}}
											onDragEnd={() => {
												draggedGroup = null;
												dropTarget = '';
											}}
										/>
									</div>
								</th>
								<td class="px-2.5 py-1.5 tabular-nums">{group.member_count ?? 0}</td>
								<td class="px-2.5 py-1.5 whitespace-nowrap">
									{Object.keys(group.permissions ?? {}).length > 0
										? $i18n.t('Custom permissions')
										: $i18n.t('Uses defaults')}
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{/if}
		{#if draggedGroup}
			<div
				role="region"
				aria-label={$i18n.t('Move to top level')}
				class="mt-1 rounded-lg px-3 py-2 text-xs transition {dropTarget === 'root'
					? 'bg-base-100/40 text-base-500 dark:bg-base-800/30 dark:text-base-400'
					: 'text-base-400 dark:text-base-500'}"
				on:dragover={(event) => {
					if (canDrop(null)) {
						event.preventDefault();
						dropTarget = 'root';
					}
				}}
				on:dragleave={() => {
					dropTarget = '';
				}}
				on:drop|preventDefault={() => moveGroup(null)}
			>
				{$i18n.t('Move to top level')}
			</div>
		{/if}

		{#if filteredGroups.length === 0}
			<div class="flex w-full flex-col items-center justify-center py-16 pb-24">
				<div class="max-w-sm text-center text-base-900 dark:text-base-100">
					<div class="mb-1.5 text-sm">{$i18n.t('No groups found')}</div>
					<div class="text-center text-xs leading-5 text-base-500">
						{$i18n.t('Use groups to organize your users and assign permissions.')}
					</div>
				</div>
			</div>
		{/if}
	</div>

	<SponsorNotice />

	{#if showDefaultPermissionsModal}
		<EditGroupModal
			bind:show={showDefaultPermissionsModal}
			tabs={['permissions']}
			permissions={defaultPermissions}
			custom={false}
			onSubmit={updateDefaultPermissionsHandler}
		/>
	{/if}
{/if}
