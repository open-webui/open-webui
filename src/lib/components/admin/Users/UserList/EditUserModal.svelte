<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	import dayjs from 'dayjs';
	import { createEventDispatcher } from 'svelte';
	import { onMount, getContext } from 'svelte';

	import { goto } from '$app/navigation';

	import {
		updateUserById,
		getUserGroupsById,
		revokeUserSessions,
		rotateUserAPIKeyById,
		deleteUserAPIKeyById
	} from '$lib/apis/users';
	import { getActivity, type ActivityItem } from '$lib/apis/activity';
	import { copyToClipboard } from '$lib/utils';
	import { config } from '$lib/stores';

	import Modal from '$lib/components/common/Modal.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	let showRevokeConfirmation = false;
	let showDeleteAPIKeyConfirmation = false;
	let showRotateAPIKeyConfirmation = false;
	let rotatedAPIKey = '';
	import localizedFormat from 'dayjs/plugin/localizedFormat';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import SettingsAlt from '$lib/components/icons/SettingsAlt.svelte';
	import ActivityIcon from '$lib/components/icons/Activity.svelte';
	import ChatBubbles from '$lib/components/icons/ChatBubbles.svelte';
	import Eye from '$lib/components/icons/Eye.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Loader from '$lib/components/common/Loader.svelte';
	import Activity from '$lib/components/chat/Activity.svelte';
	import GroupPreviewPanel from '$lib/components/admin/Users/Groups/GroupPreviewPanel.svelte';
	import UserChats from './UserChats.svelte';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import UserProfileImage from '$lib/components/chat/Settings/Account/UserProfileImage.svelte';
	import UserSettingField from '$lib/components/chat/Settings/UserSettingField.svelte';
	import UserSettingRow from '$lib/components/chat/Settings/UserSettingRow.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const dispatch = createEventDispatcher();
	dayjs.extend(localizedFormat);

	export let show = false;
	export let selectedUser;
	export let sessionUser;
	let selectedTab = 'general';

	// Settings > Account's field and action classes.
	const inputClass =
		'h-7 w-full rounded-lg border border-base-100/50 bg-base-50/40 px-2 text-xs text-base-700 outline-hidden transition-colors placeholder:text-base-300 focus:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-0/[0.03] dark:text-base-300 dark:placeholder:text-base-700 dark:focus:border-blue-500';
	const actionButtonClass =
		'text-xs text-base-500 transition-colors hover:text-base-900 dark:text-base-500 dark:hover:text-base-0';

	// Literal $i18n.t calls, so i18n:parse keeps the keys. Chats only with admin chat access on;
	// Preview never for an admin, who can reach everything.
	$: navTabs = [
		{ id: 'general', label: $i18n.t('General') },
		{ id: 'activity', label: $i18n.t('Activity') },
		...($config?.features?.enable_admin_chat_access
			? [{ id: 'chats', label: $i18n.t('Chats') }]
			: []),
		...(selectedUser?.role !== 'admin' ? [{ id: 'preview', label: $i18n.t('Preview') }] : [])
	];
	// EditGroupModal's tab buttons.
	const tabButtonClass = (active: boolean) =>
		`flex items-center gap-1.5 h-7 px-2 md:w-full shrink-0 rounded-lg text-xs text-start transition-colors duration-75 ${
			active
				? 'font-medium text-base-900 dark:text-base-0 bg-base-50 dark:bg-base-0/[0.04]'
				: 'text-base-600 hover:text-base-700 dark:text-base-400 dark:hover:text-base-300'
		}`;

	let activity: ActivityItem[] | null = null;
	let activityCursor: string | null = null;
	let activityLoading = false;
	$: if (show && selectedTab === 'activity' && activity === null && !activityLoading)
		loadActivity();
	const loadActivity = async () => {
		activityLoading = true;
		const res = await getActivity(
			getAccessToken(),
			50,
			{},
			selectedUser.id,
			activityCursor ?? ''
		).catch((error) => {
			toast.error(`${error?.detail ?? error}`);
			return null;
		});
		// A page starts at the second the last one ended on, so drop what is already shown.
		const shown = new Set((activity ?? []).map((item) => item.id));
		activity = [...(activity ?? []), ...(res?.items ?? []).filter((item) => !shown.has(item.id))];
		activityCursor = res?.next_cursor ?? null;
		activityLoading = false;
	};

	$: if (show && selectedUser) {
		init();
	} else {
		rotatedAPIKey = '';
	}

	const init = () => {
		rotatedAPIKey = '';
		selectedTab = 'general';
		activity = null;
		activityCursor = null;
		if (selectedUser) {
			_user = { ...selectedUser, password: '' };
			loadUserGroups();
		}
	};

	let _user = {
		profile_image_url: '',
		role: 'pending',
		name: '',
		email: '',
		password: ''
	};

	let userGroups: any[] | null = null;

	const submitHandler = async () => {
		const res = await updateUserById(getAccessToken(), selectedUser.id, _user).catch((error) => {
			toast.error(`${error}`);
		});

		if (res) {
			dispatch('save');
			show = false;
		}
	};

	const loadUserGroups = async () => {
		if (!selectedUser?.id) return;
		userGroups = null;

		userGroups = await getUserGroupsById(getAccessToken(), selectedUser.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
	};
</script>

<ConfirmDialog
	bind:show={showRotateAPIKeyConfirmation}
	title={$i18n.t('Rotate API Key?')}
	message={$i18n.t(
		'This will replace the current API key. Integrations using the old key will stop working.'
	)}
	confirmLabel={$i18n.t('Rotate')}
	on:confirm={async () => {
		const target = _user;
		try {
			const key = await rotateUserAPIKeyById(selectedUser.id);
			if (show && target === _user) rotatedAPIKey = key;
			toast.success($i18n.t('API Key created.'));
		} catch (error) {
			if (error instanceof DOMException && error.name === 'AbortError') return;
			toast.error(error instanceof Error ? error.message : String(error));
		}
	}}
/>

<ConfirmDialog
	bind:show={showDeleteAPIKeyConfirmation}
	title={$i18n.t('Delete API Key?')}
	message={$i18n.t('This will revoke the current API key.')}
	confirmLabel={$i18n.t('Delete')}
	on:confirm={async () => {
		const target = _user;
		try {
			await deleteUserAPIKeyById(getAccessToken(), selectedUser.id);
			if (target === _user) rotatedAPIKey = '';
			toast.success($i18n.t('API Key deleted.'));
		} catch (error) {
			toast.error(error instanceof Error ? error.message : String(error));
		}
	}}
/>

<ConfirmDialog
	bind:show={showRevokeConfirmation}
	title={$i18n.t('Sign out all devices?')}
	message={$i18n.t('This user will need to sign in again on every device. API keys remain active.')}
	on:confirm={async () => {
		try {
			await revokeUserSessions(getAccessToken(), selectedUser.id);
			toast.success($i18n.t('All sessions revoked'));
		} catch (error) {
			toast.error(error instanceof Error ? error.message : String(error));
		}
	}}
/>

<Modal
	ariaLabel={$i18n.t('Edit User')}
	size="lg"
	className="bg-base-0 dark:bg-base-900 rounded-3xl flex flex-col md:flex-row overflow-hidden md:h-[36rem] md:min-h-0 max-h-[calc(100dvh-1.5rem)]"
	bind:show
>
	<!-- EditGroupModal's side nav: Back, then the tabs. -->
	<nav
		class="flex min-w-0 shrink-0 flex-col border-b border-base-100/30 md:min-h-0 md:w-[12rem] md:border-e md:border-b-0 dark:border-base-0/[0.02]"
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
			aria-label={$i18n.t('Edit User')}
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
					{:else if tab.id === 'activity'}
						<ActivityIcon className="size-3.5" strokeWidth="2" />
					{:else if tab.id === 'chats'}
						<ChatBubbles className="size-3.5" strokeWidth="2" />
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
				{navTabs.find((tab) => tab.id === selectedTab)?.label ?? $i18n.t('Edit User')}
			</div>
		</div>

		{#if selectedTab === 'general'}
			<form
				class="flex min-h-0 flex-1 flex-col"
				on:submit|preventDefault={() => {
					submitHandler();
				}}
			>
				<div class="min-h-0 flex-1 overflow-y-auto px-4 pt-1 pb-2">
					<!-- Settings > Account's profile fields. -->
					<div class="flex flex-col gap-2">
						<div class="pt-2">
							<UserProfileImage
								bind:profileImageUrl={_user.profile_image_url}
								user={_user}
								variant="account"
								displayName={selectedUser.name}
							/>
						</div>

						<UserSettingField label={$i18n.t('Role')} forId="edit-user-role">
							<SettingsSelect
								id="edit-user-role"
								className="w-full"
								bind:value={_user.role}
								disabled={_user.id == sessionUser.id}
								required
							>
								<option value="admin">{$i18n.t('Admin')}</option>
								<option value="user">{$i18n.t('User')}</option>
								<option value="pending">{$i18n.t('Pending')}</option>
							</SettingsSelect>
						</UserSettingField>

						<UserSettingField label={$i18n.t('Name')}>
							<input
								class={inputClass}
								type="text"
								bind:value={_user.name}
								aria-label={$i18n.t('Name')}
								placeholder={$i18n.t('Enter Your Name')}
								autocomplete="off"
								required
							/>
						</UserSettingField>

						<UserSettingField label={$i18n.t('Email')}>
							<input
								class={inputClass}
								type="text"
								inputmode="email"
								autocapitalize="off"
								autocorrect="off"
								spellcheck="false"
								bind:value={_user.email}
								aria-label={$i18n.t('Email')}
								placeholder={$i18n.t('Enter Your Email')}
								autocomplete="off"
								required
							/>
						</UserSettingField>

						<UserSettingField label={$i18n.t('New Password')}>
							<SensitiveInput
								variant="settings"
								type="password"
								aria-label={$i18n.t('New Password')}
								placeholder={$i18n.t('Enter New Password')}
								bind:value={_user.password}
								autocomplete="new-password"
								required={false}
							/>
						</UserSettingField>

						{#if (userGroups ?? []).length > 0}
							<UserSettingRow label={$i18n.t('User Groups')}>
								<div class="flex flex-wrap justify-end gap-x-2 text-xs">
									{#each userGroups as userGroup}
										<a
											class={actionButtonClass}
											href={`/settings/admin/groups/${encodeURIComponent(userGroup.id)}`}
											on:click|preventDefault={() =>
												goto(`/settings/admin/groups/${encodeURIComponent(userGroup.id)}`)}
										>
											{userGroup.name}
										</a>
									{/each}
								</div>
							</UserSettingRow>
						{/if}

						<UserSettingRow label={$i18n.t('API Key')}>
							<div class="flex items-center gap-3">
								{#if !selectedUser.archived_at}
									<button
										type="button"
										class={actionButtonClass}
										on:click={() => {
											showRotateAPIKeyConfirmation = true;
										}}>{$i18n.t('Rotate')}</button
									>
								{/if}
								<button
									type="button"
									class={actionButtonClass}
									on:click={() => {
										showDeleteAPIKeyConfirmation = true;
									}}>{$i18n.t('Delete')}</button
								>
							</div>
						</UserSettingRow>

						{#if rotatedAPIKey}
							<UserSettingField
								description={$i18n.t(
									'Copy this key now. It will not be shown here again after you close this dialog.'
								)}
							>
								<div class="flex items-center gap-2">
									<SensitiveInput
										variant="settings"
										placeholder={$i18n.t('API Key')}
										value={rotatedAPIKey}
										readOnly={true}
									/>
									<button
										type="button"
										class="shrink-0 {actionButtonClass}"
										aria-label={$i18n.t('Copy API Key')}
										on:click={async () => {
											if (await copyToClipboard(rotatedAPIKey))
												toast.success($i18n.t('Copied to clipboard'));
										}}>{$i18n.t('Copy')}</button
									>
								</div>
							</UserSettingField>
						{/if}

						{#if _user?.oauth}
							{#each Object.keys(_user.oauth) as key}
								<UserSettingRow label={`${$i18n.t('OAuth ID')} · ${key}`}>
									<span class="text-xs break-all text-base-500 dark:text-base-400"
										>{_user.oauth[key]?.sub}</span
									>
								</UserSettingRow>
							{/each}
						{/if}

						<UserSettingRow label={$i18n.t('Created at')}>
							<span class="text-xs text-base-500 dark:text-base-400">
								{dayjs(selectedUser.created_at * 1000)
									.locale($i18n.language)
									.format('LL')}
							</span>
						</UserSettingRow>

						{#if selectedUser.archived_at}
							<UserSettingRow label={$i18n.t('Archived')}>
								<span class="text-xs text-base-500 dark:text-base-400">
									{dayjs(selectedUser.archived_at * 1000)
										.locale($i18n.language)
										.format('LL')}
								</span>
							</UserSettingRow>
						{/if}
					</div>
				</div>

				<div
					class="flex shrink-0 items-center justify-between gap-1.5 px-4 pt-3 pb-4 text-sm font-normal"
				>
					<button
						type="button"
						class={actionButtonClass}
						on:click={() => {
							showRevokeConfirmation = true;
						}}>{$i18n.t('Sign out all devices')}</button
					>
					<button
						class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
						type="submit"
					>
						{$i18n.t('Save')}
					</button>
				</div>
			</form>
		{:else}
			<div class="min-h-0 flex-1 overflow-y-auto px-4 pt-1 pb-2 dark:text-base-200">
				{#if selectedTab === 'activity'}
					{#if activity === null}
						<div class="my-10 flex justify-center"><Spinner className="size-4" /></div>
					{:else}
						<Activity items={activity} own={false} />
						{#if activityCursor}
							<Loader
								on:visible={() => {
									if (!activityLoading) loadActivity();
								}}
							>
								<div class="flex justify-center py-2"><Spinner className="size-3.5" /></div>
							</Loader>
						{/if}
					{/if}
				{:else if selectedTab === 'chats'}
					<UserChats user={selectedUser} onSelect={() => (show = false)} />
				{:else if selectedTab === 'preview'}
					<GroupPreviewPanel userId={selectedUser.id} />
				{/if}
			</div>
		{/if}
	</div>
</Modal>

<style>
	input::-webkit-outer-spin-button,
	input::-webkit-inner-spin-button {
		/* display: none; <- Crashes Chrome on hover */
		-webkit-appearance: none;
		margin: 0; /* <-- Apparently some margin are still there even though it's hidden */
	}

	.tabs::-webkit-scrollbar {
		display: none; /* for Chrome, Safari and Opera */
	}

	.tabs {
		-ms-overflow-style: none; /* IE and Edge */
		scrollbar-width: none; /* Firefox */
	}

	input[type='number'] {
		-moz-appearance: textfield; /* Firefox */
	}
</style>
