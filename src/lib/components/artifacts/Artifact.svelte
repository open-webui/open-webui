<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { goto as gotoApp } from '$app/navigation';
	import {
		WEBUI_NAME,
		homeWidgets,
		mobile,
		settings,
		showSidebar,
		socket,
		user,
		withHomeWidget
	} from '$lib/stores';
	import { updateUserSettings } from '$lib/apis/users';
	import { isPinned, pins, refreshPins, togglePin } from '$lib/stores/pins';
	import { getPageContext } from '$lib/utils/page';
	import {
		deleteArtifactById,
		getArtifactById,
		updateArtifactAccessGrants,
		updateArtifactTitle,
		type Artifact,
		type ArtifactHistoryEntry
	} from '$lib/apis/artifacts';

	import PageTitle from '$lib/components/common/PageTitle.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import AccessControlModal from '$lib/components/workspace/common/AccessControlModal.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import Pin from '$lib/components/icons/Pin.svelte';
	import PinSlash from '$lib/components/icons/PinSlash.svelte';
	import HomeIcon from '$lib/components/icons/Home.svelte';
	import SidebarIcon from '$lib/components/icons/Sidebar.svelte';
	import ArtifactFrame from './ArtifactFrame.svelte';
	import ArtifactHistory from './ArtifactHistory.svelte';

	export let id: string;

	const i18n: typeof i18nType = getContext('i18n');
	const { goto, tab: pageTab } = getPageContext();

	const iconButton =
		'relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0';

	let artifact: Artifact | null = null;
	let error: string | null = null;
	let title = '';
	let selectedVersion: ArtifactHistoryEntry | null = null;
	let showHistory = false;
	let showAccessControlModal = false;
	let showDeleteConfirm = false;
	let savedAccessGrants: Artifact['access_grants'] = [];
	let editingTitle = false;
	let titleInput: HTMLInputElement;
	let frame: ArtifactFrame;

	$: canDelete = artifact && (artifact.user_id === $user?.id || $user?.role === 'admin');
	$: canShare =
		$user?.role === 'admin' ||
		(artifact?.user_id === $user?.id && $user?.permissions?.sharing?.artifacts);
	$: if (artifact) pageTab?.setTitle(artifact.title);

	const saveTitle = async () => {
		if (!artifact || !title.trim() || title.trim() === artifact.title) {
			title = artifact?.title ?? '';
			return;
		}
		const saved = await updateArtifactTitle(
			getAccessToken(),
			artifact.id,
			title.trim(),
			artifact.version_id
		).catch((e) => {
			toast.error(`${e}`);
			return null;
		});
		if (saved) {
			artifact = { ...artifact, title: saved.title, version_id: saved.version_id };
			void refreshPins(getAccessToken());
		}
		title = artifact.title;
	};

	// In a tab, the artifact's menu and rename live on the tab, as a chat's do.
	const startRename = async () => {
		if (!artifact?.write_access) return;
		title = artifact.title;
		editingTitle = true;
		await tick();
		titleInput?.focus();
		titleInput?.select();
	};

	const finishRename = async () => {
		if (!editingTitle) return;
		editingTitle = false;
		await saveTitle();
	};

	$: if (pageTab && artifact) {
		pageTab.setActions(editingTitle ? undefined : tabMenu);
		pageTab.setTitleEditor(editingTitle ? tabTitleEditor : undefined);
		pageTab.setRename(artifact.write_access ? startRename : undefined);
	}

	onDestroy(() => {
		pageTab?.setActions(undefined);
		pageTab?.setTitleEditor(undefined);
		pageTab?.setRename(undefined);
	});

	$: isOnHome = $homeWidgets.some((widget) => widget.id === id);
	const toggleHome = async () => {
		const next = isOnHome
			? $homeWidgets.filter((widget) => widget.id !== id)
			: withHomeWidget($homeWidgets, id);
		const added = !isOnHome;
		settings.set({ ...$settings, homeWidgets: next });
		try {
			await updateUserSettings(getAccessToken(), { ui: { homeWidgets: next } });
			toast.success(added ? $i18n.t('Added to Home') : $i18n.t('Removed from Home'));
		} catch (e) {
			toast.error(`${e}`);
		}
		// A widget never asks by itself, so ask about its tools here.
		if (added) await frame?.allowTools();
	};

	const load = async () => {
		try {
			artifact = await getArtifactById(getAccessToken(), id);
			if (!editingTitle) title = artifact.title;
			savedAccessGrants = structuredClone(artifact.access_grants ?? []);
		} catch (e) {
			artifact = null;
			error = `${e}`;
		}
	};

	// A model or someone else changed the page, who can open it, or that it is there at all.
	const onEvent = (event: {
		data?: { type?: string; data?: { id?: string; version_id?: string } };
	}) => {
		const { type, data } = event?.data ?? {};
		if (data?.id !== id) return;
		if (type === 'artifact:updated' && data.version_id === artifact?.version_id) return;
		if (
			type === 'artifact:updated' ||
			type === 'artifact:access:updated' ||
			type === 'artifact:deleted'
		)
			load();
	};
	onMount(() => $socket?.on('events', onEvent));
	onDestroy(() => $socket?.off('events', onEvent));

	onMount(load);
</script>

<PageTitle title={`${artifact?.title ?? $i18n.t('Artifact')} / ${$WEBUI_NAME}`} />

<div class="sr-only" aria-live="polite" aria-atomic="true">{error ?? ''}</div>

{#if artifact}
	<AccessControlModal
		bind:show={showAccessControlModal}
		bind:accessGrants={artifact.access_grants}
		accessRoles={['read', 'write']}
		share={canShare}
		sharePublic={$user?.permissions?.sharing?.public_artifacts || $user?.role === 'admin'}
		shareUsers={($user?.permissions?.access_grants?.allow_users ?? true) || $user?.role === 'admin'}
		allowGroups={($user?.permissions?.access_grants?.allow_groups ?? true) ||
			$user?.role === 'admin'}
		onChange={async () => {
			if (!artifact) return;
			try {
				const saved = await updateArtifactAccessGrants(
					getAccessToken(),
					artifact.id,
					artifact.access_grants ?? []
				);
				savedAccessGrants = structuredClone(saved.access_grants);
				toast.success($i18n.t('Saved'));
			} catch (e) {
				artifact.access_grants = structuredClone(savedAccessGrants);
				toast.error(`${e}`);
			}
		}}
	/>

	<ConfirmDialog
		bind:show={showDeleteConfirm}
		title={$i18n.t('Delete artifact?')}
		on:confirm={async () => {
			if (!artifact) return;
			const ok = await deleteArtifactById(getAccessToken(), artifact.id).catch((e) => {
				toast.error(`${e}`);
				return false;
			});
			if (!ok) return;
			void refreshPins(getAccessToken());
			goto('/library/artifacts');
		}}
	>
		<div class="text-sm text-base-500 truncate">
			{$i18n.t('This will delete')} <span class="font-normal">{artifact.title}</span>.
		</div>
	</ConfirmDialog>
{/if}

<div class="flex h-full w-full flex-col">
	{#if artifact}
		{#if !pageTab}
			<div class="flex h-10 shrink-0 items-center gap-1 px-2.5">
				{#if $mobile && !pageTab}
					<div class="{$showSidebar ? 'md:hidden' : ''} flex flex-none items-center">
						<Tooltip content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}>
							<button
								id="sidebar-toggle-button"
								class="flex size-7 items-center justify-center text-base-400 transition"
								aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
								on:click={() => showSidebar.set(!$showSidebar)}
								type="button"
							>
								<SidebarIcon className="size-4" />
							</button>
						</Tooltip>
					</div>
				{/if}

				<input
					class="min-w-0 flex-1 bg-transparent px-1 text-sm text-base-900 outline-hidden dark:text-base-100"
					bind:value={title}
					readonly={!artifact.write_access}
					aria-label={$i18n.t('Title')}
					placeholder={$i18n.t('Title')}
					on:blur={saveTitle}
					on:keydown={(e) => {
						if (e.key === 'Enter') e.currentTarget.blur();
					}}
				/>

				{#if canShare}
					<Tooltip content={$i18n.t('Share')}>
						<button
							type="button"
							class={iconButton}
							aria-label={$i18n.t('Share')}
							on:click={() => (showAccessControlModal = true)}
						>
							<Icon name="share" class="size-3.5" />
						</button>
					</Tooltip>
				{/if}

				{@render artifactMenu(iconButton)}
			</div>
		{/if}

		{#if showHistory}
			<ArtifactHistory
				{artifact}
				bind:selected={selectedVersion}
				onChange={(changed) => {
					artifact = { ...changed, user: artifact?.user };
					title = changed.title;
				}}
				onClose={() => (showHistory = false)}
			/>
		{/if}

		<div class="min-h-0 flex-1">
			<!-- Its widget on Home can't ask, so the page does -->
			<ArtifactFrame
				bind:this={frame}
				{artifact}
				versionId={selectedVersion?.id ?? null}
				onReady={() => isOnHome && frame.allowTools()}
			/>
		</div>
	{:else if error}
		<div class="p-4 text-sm text-base-500">{error}</div>
	{:else}
		<div class="flex h-full items-center justify-center"><Spinner className="size-5" /></div>
	{/if}
</div>

{#snippet artifactMenu(buttonClass: string)}
	{#if artifact}
		<Dropdown align="end" closeOnSelect>
			<button
				type="button"
				class={buttonClass}
				aria-label={$i18n.t('More')}
				title={$i18n.t('More')}
			>
				<EllipsisHorizontal className="size-3.5" />
			</button>
			<DropdownMenu slot="content" className="w-48">
				{#if artifact.write_access && pageTab}
					<button type="button" on:click={startRename}>
						<Icon name="pencil" class="size-3.5" />
						<span class="flex-1 text-start">{$i18n.t('Rename')}</span>
					</button>
				{/if}
				{#if canShare && pageTab}
					<button type="button" on:click={() => (showAccessControlModal = true)}>
						<Icon name="share" class="size-3.5" />
						<span class="flex-1 text-start">{$i18n.t('Share')}</span>
					</button>
				{/if}
				<button type="button" on:click={() => togglePin(getAccessToken(), 'artifact', id)}>
					{#if isPinned($pins, 'artifact', id)}
						<PinSlash className="size-3.5" />
						<span class="flex-1 text-start">{$i18n.t('Unpin')}</span>
					{:else}
						<Pin className="size-3.5" />
						<span class="flex-1 text-start">{$i18n.t('Pin to Sidebar')}</span>
					{/if}
				</button>
				<button type="button" on:click={toggleHome}>
					<HomeIcon className="size-3.5" />
					<span class="flex-1 text-start">
						{isOnHome ? $i18n.t('Remove from Home') : $i18n.t('Add to Home')}
					</span>
				</button>
				<button type="button" on:click={() => (showHistory = true)}>
					<Icon name="clock" class="size-3.5" />
					<span class="flex-1 text-start">{$i18n.t('History')}</span>
				</button>
				{#if canDelete}
					<hr class="border-base-50/30 dark:border-base-800/30" />
					<button type="button" on:click={() => (showDeleteConfirm = true)}>
						<GarbageBin className="size-3.5" />
						<span class="flex-1 text-start">{$i18n.t('Delete')}</span>
					</button>
				{/if}
			</DropdownMenu>
		</Dropdown>
	{/if}
{/snippet}

{#snippet tabMenu()}
	{@render artifactMenu(
		`flex ${($settings?.highContrastMode ?? false) ? 'size-6' : 'size-4'} items-center justify-center rounded text-base-400 hover:bg-base-200 hover:text-base-700 dark:hover:bg-base-0/10 dark:hover:text-base-0`
	)}
{/snippet}

{#snippet tabTitleEditor()}
	<input
		bind:this={titleInput}
		bind:value={title}
		class="min-w-0 flex-1 bg-transparent text-sm font-normal text-base-700 outline-hidden dark:text-base-300"
		aria-label={$i18n.t('Title')}
		on:click|stopPropagation
		on:keydown={(e) => {
			if (e.isComposing || e.keyCode === 229) return;
			if (e.key === 'Enter') {
				e.preventDefault();
				finishRename();
			} else if (e.key === 'Escape') {
				e.preventDefault();
				title = artifact?.title ?? '';
				editingTitle = false;
			}
		}}
		on:blur={finishRename}
	/>
{/snippet}
