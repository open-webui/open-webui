<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { SvelteFlowProvider } from '@xyflow/svelte';

	import { goto as gotoApp } from '$app/navigation';
	import { WEBUI_NAME, mobile, settings, showSidebar, socket, user } from '$lib/stores';
	import { isPinned, pins, refreshPins, togglePin } from '$lib/stores/pins';
	import { getPageContext } from '$lib/utils/page';
	import {
		deleteCanvasById,
		getCanvasById,
		updateCanvasAccessGrants,
		updateCanvasTitle,
		type Canvas
	} from '$lib/apis/canvases';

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
	import SidebarIcon from '$lib/components/icons/Sidebar.svelte';
	import ChatParticipants from '$lib/components/common/ChatParticipants.svelte';
	import CommentsDropdown from '$lib/components/comments/CommentsDropdown.svelte';
	import type { CommentsRequest } from '$lib/components/comments/CommentsPanel.svelte';
	import CanvasBoard from './CanvasBoard.svelte';
	import type { CanvasPerson } from './session';

	export let id: string;

	const i18n: typeof i18nType = getContext('i18n');
	const { goto, tab: pageTab } = getPageContext();

	const iconButton =
		'relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0';

	let canvas: Canvas | null = null;
	let error: string | null = null;
	let title = '';
	let board: CanvasBoard;
	let people: CanvasPerson[] = [];
	let commentsView: CommentsRequest | null = null;
	let importInput: HTMLInputElement;
	let showAccessControlModal = false;
	let showDeleteConfirm = false;
	let savedAccessGrants: Canvas['access_grants'] = [];
	let editingTitle = false;
	let titleInput: HTMLInputElement;

	$: canDelete = canvas && (canvas.user_id === $user?.id || $user?.role === 'admin');
	$: canShare =
		$user?.role === 'admin' ||
		(canvas?.user_id === $user?.id && $user?.permissions?.sharing?.canvas);
	$: if (canvas) pageTab?.setTitle(canvas.title);

	const saveTitle = async () => {
		if (!canvas || !title.trim() || title.trim() === canvas.title) {
			title = canvas?.title ?? '';
			return;
		}
		const saved = await updateCanvasTitle(getAccessToken(), canvas.id, title.trim()).catch((e) => {
			toast.error(`${e}`);
			return null;
		});
		if (saved) {
			canvas = { ...canvas, title: saved.title };
			void refreshPins(getAccessToken());
		}
		title = canvas.title;
	};

	// In a tab, the canvas's menu and rename live on the tab, as a chat's do.
	const startRename = async () => {
		if (!canvas?.write_access) return;
		title = canvas.title;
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

	$: if (pageTab && canvas) {
		pageTab.setActions(editingTitle ? undefined : tabMenu);
		pageTab.setTitleEditor(editingTitle ? tabTitleEditor : undefined);
		pageTab.setRename(canvas.write_access ? startRename : undefined);
	}

	onDestroy(() => {
		pageTab?.setActions(undefined);
		pageTab?.setTitleEditor(undefined);
		pageTab?.setRename(undefined);
	});

	// Links on the canvas open beside it in a tab, or here when there are no tabs.
	const open = (href: string) => {
		if (pageTab) goto(href);
		else gotoApp(href);
	};

	// Someone changed who can open or edit this canvas, or the server refused an edit.
	const onEvent = async (event: { data?: { type?: string; data?: { id?: string } } }) => {
		if (event?.data?.type !== 'canvas:access:updated' || event.data.data?.id !== id) return;
		try {
			const { write_access } = await getCanvasById(getAccessToken(), id);
			if (canvas) canvas.write_access = write_access;
		} catch (e) {
			canvas = null;
			error = `${e}`;
		}
	};
	onMount(() => $socket?.on('events', onEvent));
	onDestroy(() => $socket?.off('events', onEvent));

	onMount(async () => {
		try {
			canvas = await getCanvasById(getAccessToken(), id);
			title = canvas.title;
			savedAccessGrants = structuredClone(canvas.access_grants ?? []);
		} catch (e) {
			error = `${e}`;
		}
	});
</script>

<PageTitle title={`${canvas?.title ?? $i18n.t('Canvas')} / ${$WEBUI_NAME}`} />

<div class="sr-only" aria-live="polite" aria-atomic="true">{error ?? ''}</div>

{#if canvas}
	<AccessControlModal
		bind:show={showAccessControlModal}
		bind:accessGrants={canvas.access_grants}
		accessRoles={['read', 'write']}
		share={canShare}
		sharePublic={$user?.permissions?.sharing?.public_canvas || $user?.role === 'admin'}
		shareUsers={($user?.permissions?.access_grants?.allow_users ?? true) || $user?.role === 'admin'}
		allowGroups={($user?.permissions?.access_grants?.allow_groups ?? true) ||
			$user?.role === 'admin'}
		onChange={async () => {
			if (!canvas) return;
			try {
				const saved = await updateCanvasAccessGrants(
					getAccessToken(),
					canvas.id,
					canvas.access_grants ?? []
				);
				savedAccessGrants = structuredClone(saved.access_grants);
				toast.success($i18n.t('Saved'));
			} catch (e) {
				canvas.access_grants = structuredClone(savedAccessGrants);
				toast.error(`${e}`);
			}
		}}
	/>

	<ConfirmDialog
		bind:show={showDeleteConfirm}
		title={$i18n.t('Delete canvas?')}
		on:confirm={async () => {
			if (!canvas) return;
			const ok = await deleteCanvasById(getAccessToken(), canvas.id).catch((e) => {
				toast.error(`${e}`);
				return false;
			});
			if (!ok) return;
			void refreshPins(getAccessToken());
			goto('/library/canvases');
		}}
	>
		<div class="text-sm text-base-500 truncate">
			{$i18n.t('This will delete')} <span class="font-normal">{canvas.title}</span>.
		</div>
	</ConfirmDialog>

	<input
		bind:this={importInput}
		type="file"
		accept=".canvas,.json,application/json"
		hidden
		on:change={async () => {
			const file = importInput.files?.[0];
			if (file) await board?.importJsonCanvas(file);
			if (importInput) importInput.value = '';
		}}
	/>
{/if}

<div class="flex h-full w-full flex-col">
	{#if canvas}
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
					readonly={!canvas.write_access}
					aria-label={$i18n.t('Title')}
					placeholder={$i18n.t('Title')}
					on:blur={saveTitle}
					on:keydown={(e) => {
						if (e.key === 'Enter') e.currentTarget.blur();
					}}
				/>

				{@render boardActions()}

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

				{@render canvasMenu(iconButton)}
			</div>
		{/if}

		<div class="relative min-h-0 flex-1">
			<!-- What someone may do is fixed when the board opens, so it opens again when that changes. -->
			{#key canvas.write_access}
				<SvelteFlowProvider>
					<CanvasBoard bind:this={board} bind:people bind:commentsView {canvas} {open} />
				</SvelteFlowProvider>
			{/key}

			<!-- A tab has no header of its own. -->
			{#if pageTab}
				<div class="absolute top-3 right-3 z-20 flex items-center gap-1">
					{@render boardActions()}
				</div>
			{/if}
		</div>
	{:else if error}
		<div class="p-4 text-sm text-base-500">{error}</div>
	{:else}
		<div class="flex h-full items-center justify-center"><Spinner className="size-5" /></div>
	{/if}
</div>

<!-- People first, then the buttons, so the buttons stay put as people come and go. -->
{#snippet boardActions()}
	{#if canvas}
		{#if !canvas.write_access}
			<span class="shrink-0 px-1 text-xs text-base-500">{$i18n.t('Read only')}</span>
		{/if}
		{#if people.length}
			<div class="flex shrink-0 items-center px-1">
				<ChatParticipants participants={people} mode="presence" avatarClass="size-5" />
			</div>
		{/if}
		<CommentsDropdown
			resource={{ resource_type: 'canvas', resource_id: canvas.id }}
			bind:view={commentsView}
			className={iconButton}
			onLocate={(comment) => {
				if (!board.showComment(comment)) return false;
				commentsView = null;
				return true;
			}}
		/>
	{/if}
{/snippet}

{#snippet canvasMenu(buttonClass: string)}
	{#if canvas}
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
				{#if canvas.write_access && pageTab}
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
				<button type="button" on:click={() => togglePin(getAccessToken(), 'canvas', id)}>
					{#if isPinned($pins, 'canvas', id)}
						<PinSlash className="size-3.5" />
						<span class="flex-1 text-start">{$i18n.t('Unpin')}</span>
					{:else}
						<Pin className="size-3.5" />
						<span class="flex-1 text-start">{$i18n.t('Pin to Sidebar')}</span>
					{/if}
				</button>
				<button type="button" on:click={() => board?.exportPng()}>
					<Icon name="download" class="size-3.5" />
					<span class="flex-1 text-start">{$i18n.t('Export PNG')}</span>
				</button>
				<button type="button" on:click={() => board?.exportJsonCanvas()}>
					<Icon name="download" class="size-3.5" />
					<span class="flex-1 text-start">{$i18n.t('Export JSON Canvas')}</span>
				</button>
				{#if canvas.write_access}
					<button type="button" on:click={() => importInput?.click()}>
						<Icon name="upload" class="size-3.5" />
						<span class="flex-1 text-start">{$i18n.t('Import JSON Canvas')}</span>
					</button>
				{/if}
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
	{@render canvasMenu(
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
				title = canvas?.title ?? '';
				editingTitle = false;
			}
		}}
		on:blur={finishRename}
	/>
{/snippet}
