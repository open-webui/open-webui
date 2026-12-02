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
	import UserPlusSolid from '$lib/components/icons/UserPlusSolid.svelte';
	import WrenchSolid from '$lib/components/icons/WrenchSolid.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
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
	ariaLabel={custom
		? edit
			? $i18n.t('Edit User Group')
			: $i18n.t('Add User Group')
		: $i18n.t('Edit Default Permissions')}
	size="lg"
	bind:show
>
	<div>
		<div class=" flex justify-between dark:text-base-100 px-4 pt-3 mb-1">
			<div class=" text-sm font-medium self-center">
				{#if custom}
					{#if edit}
						{$i18n.t('Edit User Group')}
					{:else}
						{$i18n.t('Add User Group')}
					{/if}
				{:else}
					{$i18n.t('Edit Default Permissions')}
				{/if}
			</div>
			<button
				aria-label={$i18n.t('Close')}
				class="self-center rounded-lg py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200 px-0"
				on:click={() => {
					show = false;
				}}
			>
				<XMark className={'size-4'} />
			</button>
		</div>

		<div class="flex flex-col md:flex-row w-full px-4 pb-4 md:space-x-4 dark:text-base-200">
			<div class=" flex flex-col w-full sm:flex-row sm:justify-center sm:space-x-6">
				<form
					class="flex flex-col w-full"
					on:submit={(e) => {
						e.preventDefault();
						submitHandler();
					}}
				>
					<div class="flex flex-col lg:flex-row w-full h-full pb-2 lg:space-x-4">
						<div
							id="admin-settings-tabs-container"
							class="tabs flex flex-row overflow-x-auto gap-2.5 max-w-full lg:gap-1 lg:flex-col lg:flex-none lg:w-40 dark:text-base-200 text-sm font-normal text-left scrollbar-none"
						>
							{#if tabs.includes('general')}
								<button
									aria-current={selectedTab === 'general' ? 'page' : null}
									class="px-0.5 py-1 max-w-fit w-fit rounded-lg shrink-0 whitespace-nowrap flex text-right transition {selectedTab ===
									'general'
										? ''
										: ' text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'}"
									on:click={() => {
										selectedTab = 'general';
									}}
									type="button"
								>
									<div class=" self-center mr-2">
										<svg
											xmlns="http://www.w3.org/2000/svg"
											viewBox="0 0 16 16"
											fill="currentColor"
											class="w-4 h-4"
										>
											<path
												fill-rule="evenodd"
												d="M6.955 1.45A.5.5 0 0 1 7.452 1h1.096a.5.5 0 0 1 .497.45l.17 1.699c.484.12.94.312 1.356.562l1.321-1.081a.5.5 0 0 1 .67.033l.774.775a.5.5 0 0 1 .034.67l-1.08 1.32c.25.417.44.873.561 1.357l1.699.17a.5.5 0 0 1 .45.497v1.096a.5.5 0 0 1-.45.497l-1.699.17c-.12.484-.312.94-.562 1.356l1.082 1.322a.5.5 0 0 1-.034.67l-.774.774a.5.5 0 0 1-.67.033l-1.322-1.08c-.416.25-.872.44-1.356.561l-.17 1.699a.5.5 0 0 1-.497.45H7.452a.5.5 0 0 1-.497-.45l-.17-1.699a4.973 4.973 0 0 1-1.356-.562L4.108 13.37a.5.5 0 0 1-.67-.033l-.774-.775a.5.5 0 0 1-.034-.67l1.08-1.32a4.971 4.971 0 0 1-.561-1.357l-1.699-.17A.5.5 0 0 1 1 8.548V7.452a.5.5 0 0 1 .45-.497l1.699-.17c.12-.484.312-.94.562-1.356L2.629 4.107a.5.5 0 0 1 .034-.67l.774-.774a.5.5 0 0 1 .67-.033L5.43 3.71a4.97 4.97 0 0 1 1.356-.561l.17-1.699ZM6 8c0 .538.212 1.026.558 1.385l.057.057a2 2 0 0 0 2.828-2.828l-.058-.056A2 2 0 0 0 6 8Z"
												clip-rule="evenodd"
											/>
										</svg>
									</div>
									<div class=" self-center">{$i18n.t('General')}</div>
								</button>
							{/if}

							{#if tabs.includes('permissions')}
								<button
									aria-current={selectedTab === 'permissions' ? 'page' : null}
									class="px-0.5 py-1 max-w-fit w-fit rounded-lg shrink-0 whitespace-nowrap flex text-right transition {selectedTab ===
									'permissions'
										? ''
										: ' text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'}"
									on:click={() => {
										selectedTab = 'permissions';
									}}
									type="button"
								>
									<div class=" self-center mr-2">
										<WrenchSolid />
									</div>
									<div class=" self-center">{$i18n.t('Permissions')}</div>
								</button>
							{/if}

							{#if tabs.includes('users')}
								<button
									aria-current={selectedTab === 'users' ? 'page' : null}
									class="px-0.5 py-1 max-w-fit w-fit rounded-lg shrink-0 whitespace-nowrap flex text-right transition {selectedTab ===
									'users'
										? ''
										: ' text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'}"
									on:click={() => {
										selectedTab = 'users';
									}}
									type="button"
								>
									<div class=" self-center mr-2">
										<UserPlusSolid />
									</div>
									<div class=" self-center">{$i18n.t('Users')}</div>
								</button>
							{/if}

							{#if tabs.includes('preview')}
								<button
									aria-current={selectedTab === 'preview' ? 'page' : null}
									class="px-0.5 py-1 max-w-fit w-fit rounded-lg shrink-0 whitespace-nowrap flex text-right transition {selectedTab ===
									'preview'
										? ''
										: ' text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'}"
									on:click={() => {
										selectedTab = 'preview';
									}}
									type="button"
								>
									<div class=" self-center mr-2">
										<svg
											xmlns="http://www.w3.org/2000/svg"
											viewBox="0 0 16 16"
											fill="currentColor"
											class="w-4 h-4"
										>
											<path d="M8 9.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z" />
											<path
												fill-rule="evenodd"
												d="M1.38 8.28a.87.87 0 0 1 0-.566 7.003 7.003 0 0 1 13.238.006.87.87 0 0 1 0 .566A7.003 7.003 0 0 1 1.379 8.28ZM11 8a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z"
												clip-rule="evenodd"
											/>
										</svg>
									</div>
									<div class=" self-center">{$i18n.t('Preview')}</div>
								</button>
							{/if}
						</div>

						<div class="flex-1 min-w-0 mt-1 lg:mt-1 lg:h-[30rem] lg:max-h-[30rem] flex flex-col">
							<div class="w-full h-full overflow-y-auto scrollbar-hidden">
								{#if selectedTab == 'general'}
									<General
										{groups}
										groupId={group?.id}
										bind:parent_group_id
										bind:name
										bind:description
										bind:data
										{edit}
										onDelete={() => {
											showDeleteConfirmDialog = true;
										}}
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
									{#snippet membershipFilter()}
										<div class="shrink-0">
											<Select
												bind:value={membershipTab}
												items={[
													{ value: 'direct', label: $i18n.t('Direct') },
													{ value: 'inherited', label: $i18n.t('Inherited') }
												]}
												align="end"
												triggerClass="flex items-center gap-1 rounded-lg px-1 py-0.5 text-xs font-normal text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200"
											>
												<svelte:fragment slot="trigger" let:selectedLabel>
													<span>{selectedLabel}</span>
													<ChevronDown className="size-2.5" strokeWidth="2.5" />
												</svelte:fragment>
												<svelte:fragment slot="item" let:item let:selected>
													<span class="flex-1 text-left">{item.label}</span>
													<Check className="size-3.5 {selected ? '' : 'invisible'}" />
												</svelte:fragment>
											</Select>
										</div>
									{/snippet}
									{#if membershipTab === 'direct'}
										<Users bind:userCount groupId={group?.id} {onMemberChange}>
											<svelte:fragment slot="filter">{@render membershipFilter()}</svelte:fragment>
										</Users>
									{:else}
										<InheritedMembers groupId={group?.id} {groups}>
											<svelte:fragment slot="filter">{@render membershipFilter()}</svelte:fragment>
										</InheritedMembers>
									{/if}
								{:else if selectedTab == 'preview'}
									<GroupPreviewPanel groupId={group?.id} />
								{/if}
							</div>

							{#if ['general', 'permissions'].includes(selectedTab)}
								<div class="flex justify-between items-center pt-3 text-sm font-normal gap-1.5">
									<div>
										{#if selectedTab === 'permissions'}
											<Tooltip
												content={custom
													? $i18n.t(
															'Reset group permissions to match the current default user permissions'
														)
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
						</div>
					</div>

					<!-- <div
						class=" tabs flex flex-row overflow-x-auto gap-2.5 text-sm font-normal border-b border-b-base-800 scrollbar-hidden"
					>
						{#if tabs.includes('display')}
							<button
								class="px-0.5 pb-1.5 min-w-fit flex text-right transition border-b-2 {selectedTab ===
								'display'
									? ' dark:border-base-0'
									: 'border-transparent text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'}"
								on:click={() => {
									selectedTab = 'display';
								}}
								type="button"
							>
								{$i18n.t('Display')}
							</button>
						{/if}

						{#if tabs.includes('permissions')}
							<button
								class="px-0.5 pb-1.5 min-w-fit flex text-right transition border-b-2 {selectedTab ===
								'permissions'
									? '  dark:border-base-0'
									: 'border-transparent text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'}"
								on:click={() => {
									selectedTab = 'permissions';
								}}
								type="button"
							>
								{$i18n.t('Permissions')}
							</button>
						{/if}

						{#if tabs.includes('users')}
							<button
								class="px-0.5 pb-1.5 min-w-fit flex text-right transition border-b-2 {selectedTab ===
								'users'
									? ' dark:border-base-0'
									: ' border-transparent text-base-300 dark:text-base-600 hover:text-base-700 dark:hover:text-base-0'}"
								on:click={() => {
									selectedTab = 'users';
								}}
								type="button"
							>
								{$i18n.t('Users')} ({userIds.length})
							</button>
						{/if}
					</div> -->
				</form>
			</div>
		</div>
	</div>
</Modal>
