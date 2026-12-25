<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onMount } from 'svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	import { getGroups, getGroupById, getGroupInfoById } from '$lib/apis/groups';
	import { getTeams, getTeamInfoById } from '$lib/apis/teams';
	import { config, user } from '$lib/stores';
	import TeamIcon from '$lib/components/teams/TeamIcon.svelte';
	import { getUserInfoById } from '$lib/apis/users';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import LockClosed from '$lib/components/icons/LockClosed.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import GlobeAlt from '$lib/components/icons/GlobeAlt.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import AddAccessModal from './AddAccessModal.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import ProfilePreview from '$lib/components/channel/Messages/Message/ProfilePreview.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import { withListFocus } from '$lib/utils/listFocus';

	type AccessGrant = {
		id?: string;
		principal_type: 'user' | 'group' | 'team' | 'anyone';
		principal_id: string;
		permission: 'read' | 'write';
	};

	type LegacyAccessControl = {
		read: { group_ids: string[]; user_ids: string[] };
		write: { group_ids: string[]; user_ids: string[] };
	};

	export let onChange: Function = () => {};
	let saving = false;

	export let accessRoles = ['read'];
	export let labels: Partial<
		Record<'title' | 'public' | 'private' | 'read' | 'write' | 'empty', string>
	> = {};
	export let accessGrants: AccessGrant[] | any = [];
	export let accessControl: any = undefined;

	export let share = true;
	export let sharePublic = true;
	export let shareOpen = false;
	export let shareUsers = true;
	export let allowGroups = true;
	// Admin-configured resources (connections, tool servers, machines) are checked against groups only.
	export let allowTeams = true;
	export let defaultPermission: 'read' | 'write' = 'read';

	let groups: any[] = [];
	const resolvingGroupIds = new Set<string>();
	let teams: any[] = [];
	const resolvingTeamIds = new Set<string>();

	// The legacy access_control shape has no place for teams, so teams need the grant list.
	$: shareTeams =
		allowTeams &&
		accessControl === undefined &&
		($config?.features?.enable_teams ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.access_grants?.allow_teams ?? true));
	let userById: Record<string, any> = {};
	const resolvingUserIds = new Set<string>();

	let showAddAccessModal = false;
	$: visibility = getVisibility(accessGrants ?? []);
	$: visibilityOptions = [
		{ value: 'private' as const, label: labels.private ?? $i18n.t('Private') },
		...((share && sharePublic) || hasPublicReadGrant(accessGrants ?? [])
			? [{ value: 'public' as const, label: labels.public ?? $i18n.t('Public') }]
			: []),
		...((share && shareOpen) || hasAnyoneReadGrant(accessGrants ?? [])
			? [{ value: 'open' as const, label: $i18n.t('Open') }]
			: [])
	];

	const dedupeAccessGrants = (grants: AccessGrant[] | null | undefined): AccessGrant[] => {
		if (!Array.isArray(grants)) return [];
		const map = new Map<string, AccessGrant>();
		for (const grant of grants) {
			if (!grant) continue;
			const key = `${grant.principal_type}:${grant.principal_id}:${grant.permission}`;
			if (!grant.principal_type || !grant.principal_id || !grant.permission) continue;
			map.set(key, {
				id: grant.id,
				principal_type: grant.principal_type,
				principal_id: grant.principal_id,
				permission: grant.permission
			});
		}
		return Array.from(map.values());
	};

	const legacyAccessControlToGrants = (accessControl: any): AccessGrant[] => {
		if (accessControl === null) {
			return [
				{
					principal_type: 'user',
					principal_id: '*',
					permission: 'read'
				}
			];
		}

		if (!accessControl || typeof accessControl !== 'object') {
			return [];
		}

		const grants: AccessGrant[] = [];
		for (const permission of ['read', 'write'] as const) {
			const entry = accessControl?.[permission] ?? {};
			for (const groupId of entry?.group_ids ?? []) {
				grants.push({
					principal_type: 'group',
					principal_id: groupId,
					permission
				});
			}
			for (const userId of entry?.user_ids ?? []) {
				grants.push({
					principal_type: 'user',
					principal_id: userId,
					permission
				});
			}
		}

		return dedupeAccessGrants(grants);
	};

	const grantsToLegacyAccessControl = (grants: AccessGrant[]): null | LegacyAccessControl => {
		const normalized = dedupeAccessGrants(grants);
		if (hasPublicReadGrant(normalized)) {
			return null;
		}

		const result: LegacyAccessControl = {
			read: { group_ids: [], user_ids: [] },
			write: { group_ids: [], user_ids: [] }
		};

		for (const grant of normalized) {
			if (!['read', 'write'].includes(grant.permission)) {
				continue;
			}

			if (grant.principal_type === 'group') {
				if (!result[grant.permission].group_ids.includes(grant.principal_id)) {
					result[grant.permission].group_ids = [
						...result[grant.permission].group_ids,
						grant.principal_id
					];
				}
			} else if (grant.principal_type === 'user' && grant.principal_id !== '*') {
				if (!result[grant.permission].user_ids.includes(grant.principal_id)) {
					result[grant.permission].user_ids = [
						...result[grant.permission].user_ids,
						grant.principal_id
					];
				}
			}
		}

		return result;
	};

	const normalizeInputToGrants = (value: any): AccessGrant[] => {
		if (value === null) {
			return legacyAccessControlToGrants(null);
		}
		if (Array.isArray(value)) {
			return dedupeAccessGrants(value);
		}
		if (value && typeof value === 'object' && ('read' in value || 'write' in value)) {
			return legacyAccessControlToGrants(value);
		}
		return [];
	};

	const stableStringify = (value: any): string => {
		try {
			return JSON.stringify(value ?? null);
		} catch {
			return '';
		}
	};

	const hasPublicReadGrant = (grants: AccessGrant[]): boolean =>
		grants.some(
			(grant) =>
				grant.principal_type === 'user' && grant.principal_id === '*' && grant.permission === 'read'
		);

	const hasAnyoneReadGrant = (grants: AccessGrant[]): boolean =>
		grants.some(
			(grant) =>
				grant.principal_type === 'anyone' &&
				grant.principal_id === '*' &&
				grant.permission === 'read'
		);

	const hasPublicWriteGrant = (grants: AccessGrant[]): boolean =>
		grants.some(
			(grant) =>
				grant.principal_type === 'user' &&
				grant.principal_id === '*' &&
				grant.permission === 'write'
		);

	const currentGrants = (grants: AccessGrant[] | any = accessGrants): AccessGrant[] =>
		Array.isArray(grants) ? (grants as AccessGrant[]) : [];

	const getPrincipalIdsByPermission = (
		principalType: 'user' | 'group' | 'team',
		permission: 'read' | 'write',
		grants: AccessGrant[] | any = accessGrants
	): string[] =>
		Array.from(
			new Set(
				currentGrants(grants)
					.filter(
						(grant) => grant.principal_type === principalType && grant.permission === permission
					)
					.map((grant) => grant.principal_id)
			)
		);

	const hasPrincipalGrant = (
		principalType: 'user' | 'group' | 'team' | 'anyone',
		principalId: string,
		permission: 'read' | 'write'
	): boolean =>
		currentGrants().some(
			(grant) =>
				grant.principal_type === principalType &&
				grant.principal_id === principalId &&
				grant.permission === permission
		);

	const commitAccessGrants = async (nextGrants: AccessGrant[]) => {
		if (saving) return;
		saving = true;
		accessGrants = dedupeAccessGrants(nextGrants);
		try {
			await onChange(accessGrants);
		} finally {
			saving = false;
		}
	};

	const getVisibility = (grants: AccessGrant[]): 'private' | 'public' | 'open' => {
		if (hasAnyoneReadGrant(grants)) return 'open';
		if (hasPublicReadGrant(grants)) return 'public';
		return 'private';
	};

	const setVisibility = (visibility: 'private' | 'public' | 'open') => {
		const filtered = currentGrants().filter(
			(grant) =>
				!(
					(grant.principal_type === 'user' || grant.principal_type === 'anyone') &&
					grant.principal_id === '*'
				)
		);
		if (visibility === 'public') {
			filtered.push({
				principal_type: 'user',
				principal_id: '*',
				permission: 'read'
			});
		} else if (visibility === 'open') {
			filtered.push({
				principal_type: 'anyone',
				principal_id: '*',
				permission: 'read'
			});
		}
		commitAccessGrants(filtered);
	};

	const togglePublicWrite = () => {
		let next = [...currentGrants()];
		if (hasPublicWriteGrant(next)) {
			next = next.filter(
				(grant) =>
					!(
						grant.principal_type === 'user' &&
						grant.principal_id === '*' &&
						grant.permission === 'write'
					)
			);
		} else {
			next = upsertPrincipalGrant('user', '*', 'write', next);
		}
		commitAccessGrants(next);
	};

	const upsertPrincipalGrant = (
		principalType: 'user' | 'group' | 'team' | 'anyone',
		principalId: string,
		permission: 'read' | 'write',
		grants: AccessGrant[]
	): AccessGrant[] => {
		if (
			grants.some(
				(grant) =>
					grant.principal_type === principalType &&
					grant.principal_id === principalId &&
					grant.permission === permission
			)
		) {
			return grants;
		}
		return [
			...grants,
			{
				principal_type: principalType,
				principal_id: principalId,
				permission
			}
		];
	};

	const removePrincipalGrant = (
		principalType: 'user' | 'group' | 'team' | 'anyone',
		principalId: string,
		permission: 'read' | 'write',
		grants: AccessGrant[]
	): AccessGrant[] =>
		grants.filter(
			(grant) =>
				!(
					grant.principal_type === principalType &&
					grant.principal_id === principalId &&
					grant.permission === permission
				)
		);

	let listElement: HTMLDivElement;
	let addAccessButton: HTMLButtonElement;

	const removePrincipal = (
		principalType: 'user' | 'group' | 'team' | 'anyone',
		principalId: string
	) => {
		let next = [...currentGrants()];
		next = removePrincipalGrant(principalType, principalId, 'read', next);
		next = removePrincipalGrant(principalType, principalId, 'write', next);
		commitAccessGrants(next);
	};

	const togglePrincipalWrite = (
		principalType: 'user' | 'group' | 'team' | 'anyone',
		principalId: string
	) => {
		let next = [...currentGrants()];
		const hasWrite = hasPrincipalGrant(principalType, principalId, 'write');
		if (hasWrite) {
			next = removePrincipalGrant(principalType, principalId, 'write', next);
		} else {
			next = upsertPrincipalGrant(principalType, principalId, 'read', next);
			next = upsertPrincipalGrant(principalType, principalId, 'write', next);
		}
		commitAccessGrants(next);
	};

	const ensureUsersByIds = async (userIds: string[]) => {
		const pendingIds = userIds.filter((id) => !userById[id] && !resolvingUserIds.has(id));
		if (!pendingIds.length) return;

		for (const id of pendingIds) {
			resolvingUserIds.add(id);
		}

		const fetched = await Promise.all(
			pendingIds.map(async (id) => {
				const user = await getUserInfoById(getAccessToken(), id).catch((error) => {
					console.error(error);
					return null;
				});
				return { id, user };
			})
		);

		const nextUserById = { ...userById };
		for (const item of fetched) {
			if (item.user?.id) {
				nextUserById[item.id] = item.user;
			}
			resolvingUserIds.delete(item.id);
		}
		userById = nextUserById;
	};

	const handleAddAccess = ({
		userIds,
		groupIds,
		teamIds = []
	}: {
		userIds: string[];
		groupIds: string[];
		teamIds?: string[];
	}) => {
		let next = [...currentGrants()];

		for (const teamId of teamIds) {
			if (defaultPermission === 'write') {
				next = upsertPrincipalGrant('team', teamId, 'read', next);
			}
			next = upsertPrincipalGrant('team', teamId, defaultPermission, next);
		}
		for (const groupId of groupIds) {
			if (defaultPermission === 'write') {
				next = upsertPrincipalGrant('group', groupId, 'read', next);
			}
			next = upsertPrincipalGrant('group', groupId, defaultPermission, next);
		}
		for (const userId of userIds) {
			if (defaultPermission === 'write') {
				next = upsertPrincipalGrant('user', userId, 'read', next);
			}
			next = upsertPrincipalGrant('user', userId, defaultPermission, next);
		}
		commitAccessGrants(next);
	};

	// NOTE: We must reference `accessGrants` directly in each reactive
	// expression so Svelte tracks the dependency.
	const ensureGroupsByIds = async (groupIds: string[]) => {
		const pendingIds = groupIds.filter(
			(id) => !groups.find((g) => g.id === id) && !resolvingGroupIds.has(id)
		);
		if (!pendingIds.length) return;

		for (const id of pendingIds) {
			resolvingGroupIds.add(id);
		}

		const fetched = await Promise.all(
			pendingIds.map(async (id) => {
				const group = await getGroupInfoById(getAccessToken(), id).catch((error) => {
					console.error(error);
					return null;
				});
				return group;
			})
		);

		const newGroups = fetched.filter((g) => g);
		if (newGroups.length > 0) {
			groups = [...groups, ...newGroups].filter(
				(g, index, self) => index === self.findIndex((t) => t.id === g.id)
			);
		}

		for (const id of pendingIds) {
			resolvingGroupIds.delete(id);
		}
	};

	const ensureTeamsByIds = async (teamIds: string[]) => {
		const pendingIds = teamIds.filter(
			(id) => !teams.find((team) => team.id === id) && !resolvingTeamIds.has(id)
		);
		if (!pendingIds.length) return;
		pendingIds.forEach((id) => resolvingTeamIds.add(id));
		const fetched = await Promise.all(
			pendingIds.map((id) => getTeamInfoById(getAccessToken(), id).catch(() => null))
		);
		teams = [...teams, ...fetched.filter((team) => team && !teams.some((t) => t.id === team.id))];
		pendingIds.forEach((id) => resolvingTeamIds.delete(id));
	};

	$: readTeamIds = getPrincipalIdsByPermission('team', 'read', accessGrants);
	$: writeTeamIds = getPrincipalIdsByPermission('team', 'write', accessGrants);
	$: if (readTeamIds.length > 0 || writeTeamIds.length > 0) {
		void ensureTeamsByIds([...readTeamIds, ...writeTeamIds]);
	}
	$: accessTeams = Array.from(new Set([...readTeamIds, ...writeTeamIds]))
		.map((id) => teams.find((team) => team.id === id) ?? { id, name: id })
		.sort((a, b) => a.name.localeCompare(b.name));

	$: if (readGroupIds.length > 0 || writeGroupIds.length > 0) {
		void ensureGroupsByIds([...readGroupIds, ...writeGroupIds]);
	}
	$: readGroupIds = getPrincipalIdsByPermission('group', 'read', accessGrants);
	$: writeGroupIds = getPrincipalIdsByPermission('group', 'write', accessGrants);
	$: readUserIds = getPrincipalIdsByPermission('user', 'read', accessGrants).filter(
		(id) => id !== '*'
	);
	$: writeUserIds = getPrincipalIdsByPermission('user', 'write', accessGrants).filter(
		(id) => id !== '*'
	);

	$: selectedUserIds = Array.from(new Set([...readUserIds, ...writeUserIds]));

	$: selectedUsers = selectedUserIds
		.map((id) => {
			return userById[id] ?? { id, name: id, email: '' };
		})
		.sort((a, b) => a.name.localeCompare(b.name));

	$: accessGroups = Array.from(new Set([...readGroupIds, ...writeGroupIds]))
		.map((id) => groups.find((group) => group.id === id) ?? { id, name: id })
		.sort((a, b) => a.name.localeCompare(b.name));

	$: if (selectedUserIds.length > 0) {
		void ensureUsersByIds(selectedUserIds);
	}

	$: {
		if (accessControl !== undefined) {
			const normalizedGrants = normalizeInputToGrants(accessControl);
			if (stableStringify(normalizedGrants) !== stableStringify(accessGrants)) {
				accessGrants = normalizedGrants;
			}
		}
	}

	$: {
		const normalizedGrants = normalizeInputToGrants(accessGrants);
		if (stableStringify(normalizedGrants) !== stableStringify(accessGrants)) {
			accessGrants = normalizedGrants;
		}

		if (accessControl !== undefined) {
			const nextAccessControl = grantsToLegacyAccessControl(normalizedGrants);
			if (stableStringify(nextAccessControl) !== stableStringify(accessControl)) {
				accessControl = nextAccessControl;
			}
		}
	}

	onMount(async () => {
		const res = await getGroups(getAccessToken(), true).catch((error) => {
			console.error(error);
			return [];
		});

		groups = [...groups, ...res].filter(
			(g, index, self) => index === self.findIndex((t) => t.id === g.id)
		);

		if ($config?.features?.enable_teams) {
			const mine = await getTeams(getAccessToken()).catch(() => []);
			teams = [...mine, ...teams.filter((team) => !mine.some((t) => t.id === team.id))];
		}
	});
</script>

<AddAccessModal
	bind:show={showAddAccessModal}
	{shareUsers}
	{allowGroups}
	allowTeams={shareTeams}
	{accessGrants}
	onAdd={handleAddAccess}
/>

<div class="flex flex-col gap-2" inert={saving} aria-busy={saving}>
	<div class="-mx-1 rounded-xl bg-base-50/60 px-3 py-2 dark:bg-base-0/[0.03]">
		<Tooltip
			content={!(share && sharePublic) && visibility === 'private'
				? $i18n.t('You do not have permission to make this public')
				: ''}
		>
			<Dropdown closeOnSelect>
				<button
					type="button"
					class="flex h-6 items-center gap-2 rounded-md text-[0.8125rem] font-medium text-base-800 transition hover:text-base-950 dark:text-base-200 dark:hover:text-base-0"
				>
					{#if visibility === 'private'}
						<LockClosed className="size-3.5 text-base-500 dark:text-base-400" />
					{:else}
						<GlobeAlt className="size-3.5 text-base-500 dark:text-base-400" />
					{/if}
					<span class="sr-only">{labels.title ?? $i18n.t('Visibility')}</span>
					<span>{visibilityOptions.find((option) => option.value === visibility)?.label}</span>
					<ChevronDown className="size-3 text-base-400 dark:text-base-500" strokeWidth="2" />
				</button>
				<div slot="content">
					<DropdownMenu className="min-w-40">
						{#each visibilityOptions as option}
							<button
								type="button"
								role="menuitemradio"
								aria-checked={visibility === option.value}
								on:click={() => {
									if (visibility !== option.value) setVisibility(option.value);
								}}
							>
								{#if option.value === 'private'}<LockClosed className="size-3.5" />
								{:else}<GlobeAlt className="size-3.5" />{/if}
								<span class="flex-1 text-start">{option.label}</span>
								{#if visibility === option.value}<Check className="size-3.5 text-blue-500" />{/if}
							</button>
						{/each}
					</DropdownMenu>
				</div>
			</Dropdown>
		</Tooltip>
		<p class="mt-0.5 text-xs leading-5 text-base-500 dark:text-base-400">
			{#if visibility === 'private'}
				{$i18n.t('Only select users and groups with permission can access')}
			{:else if visibility === 'public'}
				{$i18n.t('Accessible to all users')}
			{:else}
				{$i18n.t('Anyone with the link can view')}
			{/if}
		</p>

		{#if hasPublicReadGrant(accessGrants ?? []) && !hasAnyoneReadGrant(accessGrants ?? []) && accessRoles.includes('write')}
			<div
				class="flex w-full items-center justify-between gap-3 border-t border-base-100/70 pt-2 mt-2 dark:border-base-0/5"
			>
				<div class="self-center text-xs">
					{$i18n.t('Allow public write access')}
				</div>
				<Switch
					state={hasPublicWriteGrant(accessGrants ?? [])}
					ariaLabel={$i18n.t('Allow public write access')}
					on:change={() => {
						togglePublicWrite();
					}}
				/>
			</div>
		{/if}
	</div>

	<slot />

	{#if share}
		<div class="flex items-center justify-between text-xs font-normal text-base-500 my-0.5">
			<div>
				{$i18n.t('Access List')}
			</div>
			<div class="flex gap-1">
				<button
					bind:this={addAccessButton}
					class="px-2 py-1 bg-transparent hover:bg-base-100 dark:hover:bg-base-800 rounded-lg transition text-xs font-normal flex items-center gap-1"
					type="button"
					on:click={() => {
						showAddAccessModal = true;
					}}
				>
					<Plus className="size-3" />
					{$i18n.t('Add Access')}
				</button>
			</div>
		</div>

		<!-- List -->
		<div bind:this={listElement} class="flex flex-col gap-1">
			<!-- Teams, then groups -->
			{#each [...accessTeams.map( (team) => ({ ...team, principalType: 'team' as const }) ), ...accessGroups.map( (group) => ({ ...group, principalType: 'group' as const }) )] as group (`${group.principalType}:${group.id}`)}
				<div class="flex items-center gap-2 justify-between text-sm w-full transition pb-1">
					<div class="flex items-center gap-2 min-w-0 flex-1">
						{#if group.principalType === 'team'}
							<span
								class="flex size-5 items-center justify-center rounded-full bg-base-100 text-base-500 dark:bg-base-850 dark:text-base-400"
								><TeamIcon team={group} className="size-3" /></span
							>
						{:else}
							<div
								class="size-5 rounded-full bg-base-100 dark:bg-base-850 flex items-center justify-center text-xs"
							>
								{group.name.charAt(0).toUpperCase()}
							</div>
						{/if}

						<div class="min-w-0 text-sm flex items-center gap-2">
							<span class="truncate">{group.name}</span>
							{#if group.member_count != null}
								<span class="shrink-0 text-xs text-base-400 font-normal"
									>{group.member_count} {$i18n.t('members')}</span
								>
							{/if}
						</div>
					</div>

					<div class="flex justify-end items-center gap-1.5 shrink-0">
						{#if accessRoles.includes('write')}
							<select
								aria-label={$i18n.t('Access level')}
								class="bg-transparent text-sm outline-none pe-5"
								value={(group.principalType === 'team' ? writeTeamIds : writeGroupIds).includes(
									group.id
								)
									? 'write'
									: 'read'}
								on:change={(e) => {
									if (
										((e.target as HTMLSelectElement).value === 'write') !==
										(group.principalType === 'team' ? writeTeamIds : writeGroupIds).includes(
											group.id
										)
									) {
										togglePrincipalWrite(group.principalType, group.id);
									}
								}}
							>
								<option value="read">{labels.read ?? $i18n.t('Read')}</option>
								<option value="write">{labels.write ?? $i18n.t('Write')}</option>
							</select>
						{:else}
							<Badge type={'info'} content={labels.read ?? $i18n.t('Read')} />
						{/if}

						<button
							aria-label={$i18n.t('Remove {{name}}', { name: group.name })}
							class="rounded-full py-1 transition hover:text-base-900 dark:hover:text-base-100 text-base-500 dark:text-base-400 px-0"
							type="button"
							data-focus-row={`${group.principalType}:${group.id}`}
							on:click={() =>
								withListFocus(
									listElement,
									`${group.principalType}:${group.id}`,
									() => removePrincipal(group.principalType, group.id),
									addAccessButton
								)}
						>
							<XMark className="size-4" />
						</button>
					</div>
				</div>
			{/each}

			<!-- Users -->
			{#if shareUsers}
				{#each selectedUsers as user}
					<div
						class="flex items-center gap-2 justify-between text-sm w-full transition border-b border-base-50/50 dark:border-base-850/50 pb-1.5 last:border-0"
					>
						<div class="flex items-center gap-2 min-w-0 flex-1">
							<ProfilePreview {user}>
								<img
									class="rounded-full size-5 object-cover shrink-0"
									src={`${WEBUI_API_BASE_URL}/users/${user.id}/profile/image`}
									alt=""
								/>
							</ProfilePreview>
							<span class="min-w-0 truncate text-sm">{user.name ?? user.id}</span>
						</div>

						<div class="flex justify-end items-center gap-1.5 shrink-0">
							{#if accessRoles.includes('write')}
								<select
									aria-label={$i18n.t('Access level')}
									class="bg-transparent text-sm outline-none pe-5"
									value={writeUserIds.includes(user.id) ? 'write' : 'read'}
									on:change={(e) => {
										if (
											((e.target as HTMLSelectElement).value === 'write') !==
											writeUserIds.includes(user.id)
										) {
											togglePrincipalWrite('user', user.id);
										}
									}}
								>
									<option value="read">{labels.read ?? $i18n.t('Read')}</option>
									<option value="write">{labels.write ?? $i18n.t('Write')}</option>
								</select>
							{:else}
								<Badge type={'info'} content={labels.read ?? $i18n.t('Read')} />
							{/if}

							<button
								aria-label={$i18n.t('Remove {{name}}', { name: user.name ?? user.id })}
								class="rounded-full py-1 transition hover:text-base-900 dark:hover:text-base-100 text-base-500 dark:text-base-400 px-0"
								type="button"
								data-focus-row={`user:${user.id}`}
								on:click={() =>
									withListFocus(
										listElement,
										`user:${user.id}`,
										() => removePrincipal('user', user.id),
										addAccessButton
									)}
							>
								<XMark className="size-4" />
							</button>
						</div>
					</div>
				{/each}
			{/if}

			{#if getVisibility(accessGrants ?? []) === 'private' && accessGroups.length === 0 && accessTeams.length === 0 && selectedUsers.length === 0}
				<div class="text-xs text-base-500 text-center py-3">
					{labels.empty ?? $i18n.t('No access grants. Private to you.')}
				</div>
			{/if}
		</div>
	{/if}
</div>
