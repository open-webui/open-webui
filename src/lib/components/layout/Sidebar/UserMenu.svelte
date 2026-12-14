<script lang="ts">
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import HotkeyHint from '$lib/components/common/HotkeyHint.svelte';
	import { createEventDispatcher, getContext, onMount, tick } from 'svelte';

	import { goto } from '$app/navigation';
	import type { AppLayoutContext } from '$lib/types';
	import { fade, slide } from 'svelte/transition';

	import { getUsage } from '$lib/apis';
	import { getLogoutRedirectUrl, getSessionUser, userSignOut } from '$lib/apis/auths';

	import { showSettings, mobile, showSidebar, user, config, settings } from '$lib/stores';

	import { WEBUI_API_BASE_URL } from '$lib/constants';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import UserStatusModal from './UserStatusModal.svelte';
	import Emoji from '$lib/components/common/Emoji.svelte';
	import CalendarIcon from './icons/Calendar.svelte';
	import TaskListIcon from '$lib/components/icons/TaskList.svelte';
	import CanvasIcon from '$lib/components/icons/Canvas.svelte';
	import ClockIcon from './icons/Clock.svelte';
	import CodeIcon from './icons/Code.svelte';
	import EmojiFaceIcon from './icons/EmojiFace.svelte';
	import HelpCircleIcon from './icons/HelpCircle.svelte';
	import LogOutIcon from './icons/LogOut.svelte';
	import MapIcon from './icons/Map.svelte';
	import NotesIcon from './icons/Notes.svelte';
	import PinIcon from './icons/Pin.svelte';
	import PinSlashIcon from './icons/PinSlash.svelte';
	import Settings from '$lib/components/icons/Settings.svelte';
	import KeyIcon from './icons/Key.svelte';
	import UserIcon from './icons/User.svelte';
	import WorkspaceIcon from './icons/Workspace.svelte';
	import XMarkIcon from './icons/XMark.svelte';
	import { updateUserStatus, updateUserSettings } from '$lib/apis/users';
	import { toast } from 'svelte-sonner';

	const i18n = getContext('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

	export let show = false;
	let confirmSignOut = false;
	const signOut = async () => {
		const res = await userSignOut();
		localStorage.removeItem('token');
		location.href = getLogoutRedirectUrl(res?.redirect_url);
		show = false;
	};
	export let role = '';

	export let profile = false;
	export let help = false;

	export let className = 'w-[15rem]';
	export let style = '';
	export let align = 'end';

	export let showActiveUsers = true;

	let showUserStatusModal = false;
	let shiftKey = false;

	const dispatch = createEventDispatcher();

	const DEFAULT_PINNED_ITEMS = ['notes', 'workspace'];

	$: pinnedItems = $settings?.pinnedMenuItems ?? DEFAULT_PINNED_ITEMS;

	const isPinned = (id: string) => {
		return pinnedItems.includes(id);
	};

	const togglePin = async (id: string) => {
		let updated;
		if (isPinned(id)) {
			updated = pinnedItems.filter((item) => item !== id);
		} else {
			updated = [...pinnedItems, id];
		}
		await settings.set({ ...$settings, pinnedMenuItems: updated });
		await updateUserSettings(localStorage.token, { ui: { pinnedMenuItems: updated } });
	};

	let usage = null;
	const getUsageInfo = async () => {
		const res = await getUsage(localStorage.token).catch((error) => {
			console.error('Error fetching usage info:', error);
		});

		if (res) {
			usage = res;
		} else {
			usage = null;
		}
	};

	const handleDropdownChange = (state) => {
		dispatch('change', state);

		// Fetch usage info when dropdown opens, if user has permission
		if (state && ($config?.features?.enable_public_active_users_count || role === 'admin')) {
			getUsageInfo();
		}
	};
</script>

<svelte:window
	on:keydown={(e) => {
		if (e.key === 'Shift') shiftKey = true;
	}}
	on:keyup={(e) => {
		if (e.key === 'Shift') shiftKey = false;
	}}
	on:blur={() => {
		shiftKey = false;
	}}
/>

<UserStatusModal
	bind:show={showUserStatusModal}
	onSave={async () => {
		user.set(await getSessionUser(localStorage.token));
	}}
/>

<Dropdown bind:show onOpenChange={handleDropdownChange} {align}>
	<slot />

	<div slot="content">
		<DropdownMenu className="{className} font-sans text-xs" {style}>
			{#if $user}
				<div>
					<button
						role="menuitem"
						class="flex h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-xs w-full hover:bg-base-50/60 dark:hover:bg-base-800/60 transition cursor-pointer select-none text-start"
						type="button"
						on:click={async () => {
							show = false;
							await showSettings.set('account');

							if ($mobile) {
								await tick();
								showSidebar.set(false);
							}
						}}
					>
						<div class="self-center shrink-0 size-4.5 flex items-center justify-center">
							<img
								src={`${WEBUI_API_BASE_URL}/users/${$user.id}/profile/image`}
								alt=""
								class="size-4.5 rounded-full object-cover"
							/>
						</div>
						<div class="self-center min-w-0 flex-1 truncate">{$user.name}</div>

						{#if showActiveUsers && ($config?.features?.enable_public_active_users_count || role === 'admin') && usage?.user_count}
							<Tooltip
								content={usage?.model_ids && usage?.model_ids.length > 0
									? `${$i18n.t('Running')}: ${usage.model_ids.join(', ')} ✨`
									: $i18n.t('Active Users')}
							>
								<div
									class="ms-auto flex shrink-0 items-center justify-end gap-1 rounded-full px-1.5 py-0.5 text-[0.6875rem] leading-none text-base-500 dark:text-base-400"
									on:mouseenter={() => {
										if ($config?.features?.enable_public_active_users_count || role === 'admin') {
											getUsageInfo();
										}
									}}
								>
									<span class="size-1.5 rounded-full bg-green-500" />
									<span>{usage.user_count}</span>
								</div>
							</Tooltip>
						{/if}
					</button>
				</div>
			{/if}

			{#if profile}
				{#if $user?.status_emoji || $user?.status_message}
					<div class="user-menu-status">
						<div
							class="user-menu-row flex items-center w-full rounded-xl hover:bg-base-50/60 dark:hover:bg-base-800/60 transition-colors"
						>
							<button
								role="menuitem"
								class="flex flex-1 min-w-0 h-[1.6875rem] gap-2 rounded-xl px-2 cursor-pointer select-none text-xs items-center text-start"
								type="button"
								on:click={() => {
									show = false;
									showUserStatusModal = true;
								}}
							>
								{#if $user?.status_emoji}
									<div class="self-center shrink-0 size-4.5 flex items-center justify-center">
										<Emoji className="size-3.5" shortCode={$user?.status_emoji} />
									</div>
								{/if}

								<Tooltip
									content={$user?.status_message}
									className="self-center line-clamp-2 flex-1 text-start"
								>
									{$user?.status_message}
								</Tooltip>
							</button>

							<div class="self-center me-2">
								<Tooltip content={$i18n.t('Clear status')}>
									<button
										role="menuitem"
										aria-label={$i18n.t('Clear status')}
										class="flex size-5 items-center justify-center"
										type="button"
										on:click={async (e) => {
											e.preventDefault();
											e.stopPropagation();
											e.stopImmediatePropagation();

											const res = await updateUserStatus(localStorage.token, {
												status_emoji: '',
												status_message: ''
											});

											if (res) {
												toast.success($i18n.t('Status cleared successfully'));
												user.set(await getSessionUser(localStorage.token));
											} else {
												toast.error($i18n.t('Failed to clear status'));
											}
										}}
									>
										<XMarkIcon className="size-3.5 opacity-50" strokeWidth="1.5" />
									</button>
								</Tooltip>
							</div>
						</div>
					</div>
				{:else}
					<div class="user-menu-status">
						<button
							role="menuitem"
							class="w-full h-[1.6875rem] gap-2 rounded-xl px-2 hover:bg-base-50/60 dark:hover:bg-base-800/60 transition cursor-pointer select-none text-xs flex items-center text-start"
							type="button"
							on:click={() => {
								show = false;
								showUserStatusModal = true;
							}}
						>
							<div class="self-center shrink-0 size-4.5 flex items-center justify-center">
								<EmojiFaceIcon className="size-3.5" strokeWidth="1.5" />
							</div>
							<div class="self-center truncate">{$i18n.t('Update your status')}</div>
						</button>
					</div>
				{/if}
			{/if}

			{#if profile}
				<hr class="border-base-50/30 dark:border-base-800/30 my-0.5 mx-1 p-0" />
			{/if}

			{#if $user?.role === 'admin' || $user?.permissions?.workspace?.models || $user?.permissions?.workspace?.knowledge || $user?.permissions?.workspace?.prompts || $user?.permissions?.workspace?.tools || $user?.permissions?.workspace?.skills}
				<div
					class="user-menu-row flex items-center w-full rounded-xl hover:bg-base-50/60 dark:hover:bg-base-800/60 transition-colors"
				>
					<a
						role="menuitem"
						href="/workspace"
						draggable="false"
						class="flex flex-1 min-w-0 h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] cursor-pointer select-none"
						on:click={async (e) => {
							if (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1) return;
							e.preventDefault();
							show = false;
							if (appLayout?.openPageTab)
								appLayout.openPageTab({ href: '/workspace', label: $i18n.t('Workspace') });
							else goto('/workspace');
							if ($mobile) {
								await tick();
								showSidebar.set(false);
							}
						}}
					>
						<div class="self-center">
							<WorkspaceIcon className="size-3.5" strokeWidth="1.5" />
						</div>
						<div class="self-center truncate">{$i18n.t('Workspace')}</div>
					</a>
					{#if shiftKey}
						<Tooltip
							content={pinnedItems.includes('workspace')
								? $i18n.t('Unpin from Sidebar')
								: $i18n.t('Pin to Sidebar')}
						>
							<button
								aria-label={pinnedItems.includes('workspace')
									? $i18n.t('Unpin from Sidebar')
									: $i18n.t('Pin to Sidebar')}
								role="menuitem"
								type="button"
								class="p-1 me-1 rounded-lg hover:bg-base-100/60 dark:hover:bg-base-700/60 transition"
								on:click|preventDefault|stopPropagation={() => togglePin('workspace')}
							>
								{#if pinnedItems.includes('workspace')}
									<PinSlashIcon className="size-3.5" strokeWidth="1.5" />
								{:else}
									<PinIcon className="size-3.5" strokeWidth="1.5" />
								{/if}
							</button>
						</Tooltip>
					{/if}
				</div>
			{/if}

			{#if ($config?.features?.enable_notes ?? false) && ($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true))}
				<div
					class="user-menu-row flex items-center w-full rounded-xl hover:bg-base-50/60 dark:hover:bg-base-800/60 transition-colors"
				>
					<a
						role="menuitem"
						href="/notes"
						draggable="false"
						class="flex flex-1 min-w-0 h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] cursor-pointer select-none"
						on:click={async (e) => {
							if (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1) return;
							e.preventDefault();
							show = false;
							if (appLayout?.openPageTab)
								appLayout.openPageTab({ href: '/notes', label: $i18n.t('Notes') });
							else goto('/notes');
							if ($mobile) {
								await tick();
								showSidebar.set(false);
							}
						}}
					>
						<div class="self-center">
							<NotesIcon className="size-3.5" strokeWidth="1.5" />
						</div>
						<div class="self-center truncate">{$i18n.t('Notes')}</div>
					</a>
					{#if shiftKey}
						<Tooltip
							content={pinnedItems.includes('notes')
								? $i18n.t('Unpin from Sidebar')
								: $i18n.t('Pin to Sidebar')}
						>
							<button
								aria-label={pinnedItems.includes('notes')
									? $i18n.t('Unpin from Sidebar')
									: $i18n.t('Pin to Sidebar')}
								role="menuitem"
								type="button"
								class="p-1 me-1 rounded-lg hover:bg-base-100/60 dark:hover:bg-base-700/60 transition"
								on:click|preventDefault|stopPropagation={() => togglePin('notes')}
							>
								{#if pinnedItems.includes('notes')}
									<PinSlashIcon className="size-3.5" strokeWidth="1.5" />
								{:else}
									<PinIcon className="size-3.5" strokeWidth="1.5" />
								{/if}
							</button>
						</Tooltip>
					{/if}
				</div>
			{/if}

			{#if $config?.features?.enable_calendar && ($user?.role === 'admin' || $user?.permissions?.features?.calendar)}
				<div
					class="user-menu-row flex items-center w-full rounded-xl hover:bg-base-50/60 dark:hover:bg-base-800/60 transition-colors"
				>
					<a
						role="menuitem"
						href="/calendar"
						draggable="false"
						class="flex flex-1 min-w-0 h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] cursor-pointer select-none"
						on:click={async (e) => {
							if (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1) return;
							e.preventDefault();
							show = false;
							if (appLayout?.openPageTab)
								appLayout.openPageTab({ href: '/calendar', label: $i18n.t('Calendar') });
							else goto('/calendar');
							if ($mobile) {
								await tick();
								showSidebar.set(false);
							}
						}}
					>
						<div class="self-center">
							<CalendarIcon className="size-3.5" strokeWidth="1.5" />
						</div>
						<div class="self-center truncate">{$i18n.t('Calendar')}</div>
					</a>
					{#if shiftKey}
						<Tooltip
							content={pinnedItems.includes('calendar')
								? $i18n.t('Unpin from Sidebar')
								: $i18n.t('Pin to Sidebar')}
						>
							<button
								aria-label={pinnedItems.includes('calendar')
									? $i18n.t('Unpin from Sidebar')
									: $i18n.t('Pin to Sidebar')}
								role="menuitem"
								type="button"
								class="p-1 me-1 rounded-lg hover:bg-base-100/60 dark:hover:bg-base-700/60 transition"
								on:click|preventDefault|stopPropagation={() => togglePin('calendar')}
							>
								{#if pinnedItems.includes('calendar')}
									<PinSlashIcon className="size-3.5" strokeWidth="1.5" />
								{:else}
									<PinIcon className="size-3.5" strokeWidth="1.5" />
								{/if}
							</button>
						</Tooltip>
					{/if}
				</div>
			{/if}

			{#if $config?.features?.enable_automations && ($user?.role === 'admin' || $user?.permissions?.features?.automations)}
				<div
					class="user-menu-row flex items-center w-full rounded-xl hover:bg-base-50/60 dark:hover:bg-base-800/60 transition-colors"
				>
					<a
						role="menuitem"
						href="/automations"
						draggable="false"
						class="flex flex-1 min-w-0 h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] cursor-pointer select-none"
						on:click={async (e) => {
							if (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1) return;
							e.preventDefault();
							show = false;
							if (appLayout?.openPageTab)
								appLayout.openPageTab({ href: '/automations', label: $i18n.t('Automations') });
							else goto('/automations');
							if ($mobile) {
								await tick();
								showSidebar.set(false);
							}
						}}
					>
						<div class="self-center">
							<ClockIcon className="size-3.5" strokeWidth="1.5" />
						</div>
						<div class="self-center truncate">{$i18n.t('Automations')}</div>
					</a>
					{#if shiftKey}
						<Tooltip
							content={pinnedItems.includes('automations')
								? $i18n.t('Unpin from Sidebar')
								: $i18n.t('Pin to Sidebar')}
						>
							<button
								aria-label={pinnedItems.includes('automations')
									? $i18n.t('Unpin from Sidebar')
									: $i18n.t('Pin to Sidebar')}
								role="menuitem"
								type="button"
								class="p-1 me-1 rounded-lg hover:bg-base-100/60 dark:hover:bg-base-700/60 transition"
								on:click|preventDefault|stopPropagation={() => togglePin('automations')}
							>
								{#if pinnedItems.includes('automations')}
									<PinSlashIcon className="size-3.5" strokeWidth="1.5" />
								{:else}
									<PinIcon className="size-3.5" strokeWidth="1.5" />
								{/if}
							</button>
						</Tooltip>
					{/if}
				</div>
			{/if}

			{#if $config?.features?.enable_tasks && ($config?.features?.enable_folders ?? true) && ($user?.role === 'admin' || ($user?.permissions?.features?.folders ?? true))}
				<div
					class="user-menu-row flex items-center w-full rounded-xl hover:bg-base-50/60 dark:hover:bg-base-800/60 transition-colors"
				>
					<a
						role="menuitem"
						href="/tasks"
						draggable="false"
						class="flex flex-1 min-w-0 h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] cursor-pointer select-none"
						on:click={async (e) => {
							if (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1) return;
							e.preventDefault();
							show = false;
							if (appLayout?.openPageTab)
								appLayout.openPageTab({ href: '/tasks', label: $i18n.t('Tasks') });
							else goto('/tasks');
							if ($mobile) {
								await tick();
								showSidebar.set(false);
							}
						}}
					>
						<div class="self-center">
							<TaskListIcon className="size-3.5" />
						</div>
						<div class="self-center truncate">{$i18n.t('Tasks')}</div>
					</a>
					{#if shiftKey}
						<Tooltip
							content={pinnedItems.includes('tasks')
								? $i18n.t('Unpin from Sidebar')
								: $i18n.t('Pin to Sidebar')}
						>
							<button
								aria-label={pinnedItems.includes('tasks')
									? $i18n.t('Unpin from Sidebar')
									: $i18n.t('Pin to Sidebar')}
								role="menuitem"
								type="button"
								class="p-1 me-1 rounded-lg hover:bg-base-100/60 dark:hover:bg-base-700/60 transition"
								on:click|preventDefault|stopPropagation={() => togglePin('tasks')}
							>
								{#if pinnedItems.includes('tasks')}
									<PinSlashIcon className="size-3.5" strokeWidth="1.5" />
								{:else}
									<PinIcon className="size-3.5" strokeWidth="1.5" />
								{/if}
							</button>
						</Tooltip>
					{/if}
				</div>
			{/if}

			{#if $config?.features?.enable_canvas}
				<div
					class="user-menu-row flex items-center w-full rounded-xl hover:bg-base-50/60 dark:hover:bg-base-800/60 transition-colors"
				>
					<a
						role="menuitem"
						href="/canvases"
						draggable="false"
						class="flex flex-1 min-w-0 h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] cursor-pointer select-none"
						on:click={async (e) => {
							if (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1) return;
							e.preventDefault();
							show = false;
							if (appLayout?.openPageTab)
								appLayout.openPageTab({ href: '/canvases', label: $i18n.t('Canvas') });
							else goto('/canvases');
							if ($mobile) {
								await tick();
								showSidebar.set(false);
							}
						}}
					>
						<div class="self-center">
							<CanvasIcon className="size-3.5" />
						</div>
						<div class="self-center truncate">{$i18n.t('Canvas')}</div>
					</a>
					{#if shiftKey}
						<Tooltip
							content={pinnedItems.includes('canvas')
								? $i18n.t('Unpin from Sidebar')
								: $i18n.t('Pin to Sidebar')}
						>
							<button
								aria-label={pinnedItems.includes('canvas')
									? $i18n.t('Unpin from Sidebar')
									: $i18n.t('Pin to Sidebar')}
								role="menuitem"
								type="button"
								class="p-1 me-1 rounded-lg hover:bg-base-100/60 dark:hover:bg-base-700/60 transition"
								on:click|preventDefault|stopPropagation={() => togglePin('canvas')}
							>
								{#if pinnedItems.includes('canvas')}
									<PinSlashIcon className="size-3.5" strokeWidth="1.5" />
								{:else}
									<PinIcon className="size-3.5" strokeWidth="1.5" />
								{/if}
							</button>
						</Tooltip>
					{/if}
				</div>
			{/if}

			{#if role === 'admin'}
				<div
					class="user-menu-row flex items-center w-full rounded-xl hover:bg-base-50/60 dark:hover:bg-base-800/60 transition-colors"
				>
					<a
						role="menuitem"
						href="/playground"
						draggable="false"
						class="flex flex-1 min-w-0 h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] cursor-pointer select-none"
						on:click={async (e) => {
							if (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1) return;
							e.preventDefault();
							show = false;
							if (appLayout?.openPageTab)
								appLayout.openPageTab({ href: '/playground', label: $i18n.t('Playground') });
							else goto('/playground');
							if ($mobile) {
								await tick();
								showSidebar.set(false);
							}
						}}
					>
						<div class="self-center">
							<CodeIcon className="size-3.5" strokeWidth="1.5" />
						</div>
						<div class="self-center truncate">{$i18n.t('Playground')}</div>
					</a>
					{#if shiftKey}
						<Tooltip
							content={pinnedItems.includes('playground')
								? $i18n.t('Unpin from Sidebar')
								: $i18n.t('Pin to Sidebar')}
						>
							<button
								aria-label={pinnedItems.includes('playground')
									? $i18n.t('Unpin from Sidebar')
									: $i18n.t('Pin to Sidebar')}
								role="menuitem"
								type="button"
								class="p-1 me-1 rounded-lg hover:bg-base-100/60 dark:hover:bg-base-700/60 transition"
								on:click|preventDefault|stopPropagation={() => togglePin('playground')}
							>
								{#if pinnedItems.includes('playground')}
									<PinSlashIcon className="size-3.5" strokeWidth="1.5" />
								{:else}
									<PinIcon className="size-3.5" strokeWidth="1.5" />
								{/if}
							</button>
						</Tooltip>
					{/if}
				</div>
			{/if}

			{#if help}
				<hr class="border-base-50/30 dark:border-base-800/30 my-0.5 mx-1 p-0" />

				<!-- {$i18n.t('Help')} -->

				{#if $user?.role === 'admin'}
					<a
						role="menuitem"
						href="https://docs.openwebui.com"
						target="_blank"
						draggable="false"
						class="flex h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] w-full hover:bg-base-50/60 dark:hover:bg-base-800/60 transition cursor-pointer select-none"
						id="chat-share-button"
						on:click={() => {
							show = false;
						}}
					>
						<div class="self-center">
							<HelpCircleIcon className="size-3.5" />
						</div>
						<div class=" self-center truncate">{$i18n.t('Documentation')}</div>
					</a>

					<!-- Releases -->
					<a
						role="menuitem"
						href="https://github.com/open-webui/open-webui/releases"
						target="_blank"
						draggable="false"
						class="flex h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] w-full hover:bg-base-50/60 dark:hover:bg-base-800/60 transition cursor-pointer select-none"
						id="chat-share-button"
						on:click={() => {
							show = false;
						}}
					>
						<div class="self-center">
							<MapIcon className="size-3.5" />
						</div>
						<div class=" self-center truncate">{$i18n.t('Releases')}</div>
					</a>
				{/if}

				<button
					role="menuitem"
					class="flex h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] w-full hover:bg-base-50/60 dark:hover:bg-base-800/60 transition cursor-pointer select-none"
					type="button"
					id="chat-share-button"
					on:click={async () => {
						show = false;
						showSettings.set('shortcuts');

						if ($mobile) {
							await tick();
							showSidebar.set(false);
						}
					}}
				>
					<div class="self-center">
						<KeyIcon className="size-3.5" />
					</div>
					<div class=" self-center truncate">{$i18n.t('Keyboard')}</div>
					<HotkeyHint name="showShortcuts" className="ms-auto" />
				</button>
			{/if}

			<!-- The sidebar's section checklist: the way back once every section is hidden. -->
			<slot name="sidebar" />

			<hr class="border-base-50/30 dark:border-base-800/30 my-0.5 mx-1 p-0" />

			{#if role === 'admin'}
				<a
					role="menuitem"
					href="/settings/admin/users"
					draggable="false"
					class="flex h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] w-full hover:bg-base-50/60 dark:hover:bg-base-800/60 transition cursor-pointer select-none"
					on:click={async (e) => {
						if (e.metaKey || e.ctrlKey || e.shiftKey || e.button === 1) {
							return;
						}
						e.preventDefault();
						show = false;
						showSettings.set('admin:users');
						if ($mobile) {
							await tick();
							showSidebar.set(false);
						}
					}}
				>
					<div class="self-center">
						<UserIcon className="size-3.5" strokeWidth="1.5" />
					</div>
					<div class=" self-center truncate">{$i18n.t('User Management')}</div>
				</a>
			{/if}

			<button
				role="menuitem"
				class="flex h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] w-full hover:bg-base-50/60 dark:hover:bg-base-800/60 transition cursor-pointer select-none"
				type="button"
				on:click={async () => {
					show = false;

					await showSettings.set(true);

					if ($mobile) {
						await tick();
						showSidebar.set(false);
					}
				}}
			>
				<div class="self-center">
					<Settings className="size-3.5" strokeWidth="1.5" />
				</div>
				<div class=" self-center truncate">{$i18n.t('Settings')}</div>
				<HotkeyHint name="openSettings" className="ms-auto" />
			</button>

			<button
				role="menuitem"
				class="flex h-[1.6875rem] items-center gap-2 rounded-xl px-2 text-[0.8125rem] w-full hover:bg-base-50/60 dark:hover:bg-base-800/60 transition cursor-pointer select-none"
				type="button"
				on:click={async () => {
					const { hasChatViewDrafts } = await import('$lib/stores/chatViewStates');
					if (hasChatViewDrafts()) confirmSignOut = true;
					else await signOut();
				}}
			>
				<div class="self-center">
					<LogOutIcon className="size-3.5" strokeWidth="1.5" />
				</div>
				<div class=" self-center truncate">{$i18n.t('Sign Out')}</div>
			</button>
		</DropdownMenu>
	</div>
</Dropdown>

<ConfirmDialog
	bind:show={confirmSignOut}
	title={$i18n.t('Unsaved changes')}
	message={$i18n.t('Discard unsaved file edits and sign out?')}
	confirmLabel={$i18n.t('Sign Out')}
	on:confirm={signOut}
/>
