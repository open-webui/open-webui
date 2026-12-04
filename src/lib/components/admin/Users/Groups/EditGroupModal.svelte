<script lang="ts">
	import { toast } from 'svelte-sonner';
	import { getContext, onMount } from 'svelte';
	const i18n = getContext<import('svelte/store').Writable<import('i18next').i18n>>('i18n');

	import Spinner from '$lib/components/common/Spinner.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import General from './General.svelte';
	import Permissions from './Permissions.svelte';
	import Users from './Users.svelte';
	import InheritedMembers from './InheritedMembers.svelte';
	import { getGroupPreview } from '$lib/apis/groups';
	import GroupPreviewPanel from './GroupPreviewPanel.svelte';
	import { DEFAULT_PERMISSIONS } from '$lib/constants/permissions';
	import { getUserDefaultPermissions, getUserDefaultPermissionsDefaults } from '$lib/apis/users';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import SettingsAlt from '$lib/components/icons/SettingsAlt.svelte';
	import Lock from '$lib/components/icons/Lock.svelte';
	import UsersIcon from '$lib/components/icons/Users.svelte';
	import Eye from '$lib/components/icons/Eye.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Check from '$lib/components/icons/Check.svelte';

	export let onSubmit: Function = () => {};
	export let onDelete: Function = () => {};
	export let onMemberChange: Function = () => {};

	export let show = false;
	export let edit = false;

	export let group: any = null;
	export let groups: import('../Groups.svelte').GroupListItem[] = [];
	let parent_group_id: string | null = null;
	let membershipTab = 'direct';
	let inheritedPermissions: Record<string, any> = {};
	let loadedParent: string | null | undefined = undefined;
	let inheritanceRequest = 0;
	async function loadInheritance(parentId: string | null) {
		loadedParent = parentId;
		const request = ++inheritanceRequest;
		inheritedPermissions = defaultPermissions;
		if (!parentId) return;
		try {
			const preview = await getGroupPreview(localStorage.token, parentId);
			if (request === inheritanceRequest) inheritedPermissions = preview.effective_permissions;
		} catch (e) {
			if (request === inheritanceRequest && show) toast.error(String(e));
		}
	}
	$: deleteMessage = group?.parent_group_id
		? $i18n.t(
				'Delete {{name}}? Its child groups will move to {{parent}}. Permissions and direct memberships belonging to this group will be removed.',
				{
					name: group?.name,
					parent: groups.find((item) => item.id === group.parent_group_id)?.path
				}
			)
		: $i18n.t(
				'Delete {{name}}? Its child groups will become top-level groups. Permissions and direct memberships belonging to this group will be removed.',
				{ name: group?.name }
			);
	export let defaultPermissions: Record<string, any> = {};

	export let custom = true;

	export let tabs = ['general', 'permissions', 'users'];

	let selectedTab = 'general';
	let loading = false;
	let showDeleteConfirmDialog = false;
	let showResetConfirmDialog = false;

	let userCount = 0;

	export let name = '';
	export let description = '';
	export let data: Record<string, any> = {};

	export let permissions = DEFAULT_PERMISSIONS;

	const submitHandler = async () => {
		loading = true;

		const group = {
			name,
			description,
			data,
			permissions,
			...(custom ? { parent_group_id } : {})
		};

		try {
			if (await onSubmit(group)) show = false;
		} catch (error) {
			toast.error(String(error));
		} finally {
			loading = false;
		}
	};

	const resetToDefaultsHandler = async () => {
		try {
			// For user groups: reset to current global default permissions
			// For default permissions modal: reset to stock/env-var configuration
			const defaults = custom
				? await getUserDefaultPermissions(localStorage.token)
				: await getUserDefaultPermissionsDefaults(localStorage.token);
			if (defaults) {
				permissions = {
					workspace: { ...DEFAULT_PERMISSIONS.workspace, ...defaults.workspace },
					sharing: { ...DEFAULT_PERMISSIONS.sharing, ...defaults.sharing },
					access_grants: { ...DEFAULT_PERMISSIONS.access_grants, ...defaults.access_grants },
					chat: { ...DEFAULT_PERMISSIONS.chat, ...defaults.chat },
					features: { ...DEFAULT_PERMISSIONS.features, ...defaults.features },
					settings: { ...DEFAULT_PERMISSIONS.settings, ...defaults.settings }
				};
				toast.success($i18n.t('Permissions reset to defaults'));
			}
		} catch (error) {
			toast.error(`${error}`);
		}
	};

	const init = () => {
		if (group) {
			name = group.name;
			parent_group_id = group.parent_group_id ?? null;
			description = group.description;
			const loadedPermissions: Record<string, any> = group?.permissions ?? {};
			// Create fresh object from defaults, then overlay loaded values
			permissions = {
				workspace: { ...DEFAULT_PERMISSIONS.workspace, ...loadedPermissions.workspace },
				sharing: { ...DEFAULT_PERMISSIONS.sharing, ...loadedPermissions.sharing },
				access_grants: { ...DEFAULT_PERMISSIONS.access_grants, ...loadedPermissions.access_grants },
				chat: { ...DEFAULT_PERMISSIONS.chat, ...loadedPermissions.chat },
				features: { ...DEFAULT_PERMISSIONS.features, ...loadedPermissions.features },
				settings: { ...DEFAULT_PERMISSIONS.settings, ...loadedPermissions.settings }
			};
			data = structuredClone(group?.data ?? {});

			userCount = group?.member_count ?? 0;
		}
	};

	$: if (show) {
		init();
	}
	$: if (!show) {
		loadedParent = undefined;
		inheritanceRequest++;
		membershipTab = 'direct';
	}

	$: if (show && parent_group_id !== loadedParent) loadInheritance(parent_group_id);

	onMount(() => {
		selectedTab = tabs[0];
		init();
	});

	$: title = custom
		? edit
			? $i18n.t('Edit User Group')
			: $i18n.t('Add User Group')
		: $i18n.t('Edit Default Permissions');
	// Literal $i18n.t calls, so i18n:parse keeps the keys.
	$: navTabs = [
		{ id: 'general', label: $i18n.t('General') },
		{ id: 'permissions', label: $i18n.t('Permissions') },
		{ id: 'users', label: $i18n.t('Users') },
		{ id: 'preview', label: $i18n.t('Preview') }
	].filter((tab) => tabs.includes(tab.id));
	// FolderModal's tab buttons.
	const tabButtonClass = (active: boolean) =>
		`flex items-center gap-1.5 h-7 px-2 md:w-full shrink-0 rounded-lg text-xs text-left transition-colors duration-75 ${
			active
				? 'font-medium text-base-900 dark:text-base-0 bg-base-50 dark:bg-base-0/[0.04]'
				: 'text-base-600 hover:text-base-700 dark:text-base-400 dark:hover:text-base-300'
		}`;
</script>

<ConfirmDialog
	bind:show={showDeleteConfirmDialog}
	title={$i18n.t('Delete group')}
	message={deleteMessage}
	on:confirm={async () => {
		try {
			if (await onDelete()) show = false;
		} catch (error) {
			toast.error(String(error));
		}
	}}
/>

<ConfirmDialog
	bind:show={showResetConfirmDialog}
	title={$i18n.t('Reset to Defaults')}
	message={$i18n.t(
		'Are you sure you want to reset all permissions to their default values? You will still need to save to apply the changes.'
	)}
	on:confirm={() => {
		resetToDefaultsHandler();
	}}
/>

<Modal
	ariaLabel={title}
	size="lg"
	className="bg-base-0 dark:bg-base-900 rounded-3xl flex flex-col md:flex-row overflow-hidden md:h-[36rem] md:min-h-0 max-h-[calc(100dvh-1.5rem)]"
	bind:show
>
	<!-- Edit Folder's and Edit Team's side nav: Back, then the tabs. -->
	<nav
		class="flex min-w-0 shrink-0 flex-col border-b border-base-100/30 md:min-h-0 md:w-[12rem] md:border-r md:border-b-0 dark:border-base-0/[0.02]"
	>
		<div class="m-1 flex shrink-0 items-center gap-1 md:mb-0">
			<button
				class="flex h-7 flex-1 items-center gap-1.5 rounded-lg px-2 text-xs text-base-600 transition-colors duration-75 hover:text-base-700 dark:text-base-500 dark:hover:text-base-300"
				type="button"
				on:click={() => (show = false)}
			>
				<ChevronLeft className="size-3" strokeWidth="2" />
				<span>{$i18n.t('Back')}</span>
			</button>
		</div>
		<div
			role="tablist"
			aria-label={title}
			class="tabs flex min-w-0 gap-px overflow-x-auto p-1 scrollbar-none md:flex-col"
		>
			{#each navTabs as tab (tab.id)}
				<button
					type="button"
					role="tab"
					aria-selected={selectedTab === tab.id}
					class={tabButtonClass(selectedTab === tab.id)}
					on:click={() => (selectedTab = tab.id)}
				>
					{#if tab.id === 'general'}
						<SettingsAlt className="size-3.5" strokeWidth="2" />
					{:else if tab.id === 'permissions'}
						<Lock className="size-3.5" strokeWidth="2" />
					{:else if tab.id === 'users'}
						<UsersIcon className="size-3.5" strokeWidth="2" />
					{:else}
						<Eye className="size-3.5" strokeWidth="2" />
					{/if}
					<span>{tab.label}</span>
				</button>
			{/each}
		</div>
	</nav>

	<div class="flex min-h-0 min-w-0 flex-1 flex-col">
		<div class="flex shrink-0 justify-between px-4 pt-3 pb-1 dark:text-base-300">
			<div class="self-center text-sm">
				{navTabs.find((tab) => tab.id === selectedTab)?.label ?? title}
			</div>
		</div>

		<form
			class="flex min-h-0 flex-1 flex-col"
			on:submit={(e) => {
				e.preventDefault();
				submitHandler();
			}}
		>
			<div class="min-h-0 flex-1 overflow-y-auto px-4 pt-1 pb-2 dark:text-base-200">
				{#if selectedTab == 'general'}
					<General
						{groups}
						groupId={group?.id}
						bind:parent_group_id
						bind:name
						bind:description
						bind:data
					/>
				{:else if selectedTab == 'permissions'}
					{#if custom && parent_group_id}
						<p class="text-xs text-base-500 mb-3">
							{$i18n.t(
								'Parent permissions are inherited. Disabling a local permission does not revoke inherited access.'
							)}
						</p>
					{/if}
					<Permissions
						bind:permissions
						defaultPermissions={custom ? inheritedPermissions : defaultPermissions}
					/>
				{:else if selectedTab == 'users'}
					<!-- FilterMenu's circle trigger and radio items; the dot shows when it isn't Direct. -->
					{#snippet membershipFilter()}
						<Dropdown align="end">
							<button
								type="button"
								class="relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 transition-colors hover:bg-base-100 hover:text-base-900 disabled:cursor-not-allowed disabled:opacity-60 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0 {membershipTab ===
								'inherited'
									? 'text-base-800 dark:text-base-100'
									: 'text-base-500 dark:text-base-400'}"
								aria-label={$i18n.t('Filter')}
								title={$i18n.t('Filter')}
							>
								<svg
									class="size-3.75"
									viewBox="0 0 16 16"
									fill="none"
									stroke="currentColor"
									stroke-width="1.5"
									stroke-linecap="round"
									aria-hidden="true"><path d="M2.5 4h11M4.5 8h7M6.5 12h3" /></svg
								>
								{#if membershipTab === 'inherited'}
									<span
										class="absolute -top-0.5 -right-0.5 size-1.5 rounded-full bg-base-800 dark:bg-base-100"
									></span>
								{/if}
							</button>
							<DropdownMenu slot="content" className="w-40">
								{#each [['direct', $i18n.t('Direct')], ['inherited', $i18n.t('Inherited')]] as [value, label] (value)}
									<button
										type="button"
										role="menuitemradio"
										aria-checked={membershipTab === value}
										on:click={() => (membershipTab = value)}
									>
										<span class="min-w-0 flex-1 truncate text-left">{label}</span>
										{#if membershipTab === value}<Check className="size-3! shrink-0" />{/if}
									</button>
								{/each}
							</DropdownMenu>
						</Dropdown>
					{/snippet}
					{#if membershipTab === 'direct'}
						<Users bind:userCount groupId={group?.id} {onMemberChange} filter={membershipFilter} />
					{:else}
						<InheritedMembers groupId={group?.id} {groups} filter={membershipFilter} />
					{/if}
				{:else if selectedTab == 'preview'}
					<GroupPreviewPanel groupId={group?.id} />
				{/if}
			</div>

			{#if ['general', 'permissions'].includes(selectedTab)}
				<div
					class="flex shrink-0 items-center justify-between gap-1.5 px-4 pt-3 pb-4 text-sm font-normal"
				>
					<div>
						{#if selectedTab === 'general' && edit && custom}
							<button
								class="text-xs font-normal text-base-500 hover:text-base-700 dark:text-base-500 dark:hover:text-base-300 transition hover:underline"
								type="button"
								on:click={() => {
									showDeleteConfirmDialog = true;
								}}
							>
								{$i18n.t('Delete group')}
							</button>
						{:else if selectedTab === 'permissions'}
							<Tooltip
								content={custom
									? $i18n.t('Reset group permissions to match the current default user permissions')
									: $i18n.t('Reset all permissions to their initial configuration values')}
							>
								<button
									class="text-xs font-normal text-base-500 hover:text-base-700 dark:text-base-500 dark:hover:text-base-300 transition hover:underline"
									type="button"
									on:click={() => {
										showResetConfirmDialog = true;
									}}
								>
									{$i18n.t('Reset to Defaults')}
								</button>
							</Tooltip>
						{/if}
					</div>

					<button
						class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0 disabled:cursor-not-allowed"
						type="submit"
						disabled={loading || (custom && !name?.trim())}
					>
						{$i18n.t('Save')}

						{#if loading}
							<span class="shrink-0">
								<Spinner className="size-3" />
							</span>
						{/if}
					</button>
				</div>
			{/if}
		</form>
	</div>
</Modal>
