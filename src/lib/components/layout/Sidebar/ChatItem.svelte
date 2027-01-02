<script context="module" lang="ts">
	/** Shared 1×1 transparent drag preview; avoids one Image per sidebar row */
	const invisibleDragImage = new Image();
	invisibleDragImage.src =
		'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=';

	/**
	 * At most one chat hover preview may be open across all ChatItem instances.
	 * bits-ui's safe-polygon close only re-evaluates on pointermove, so a
	 * preview can be left open when the pointer stops on a neighboring row
	 * while still inside the previous row's grace area; opening a preview
	 * therefore force-closes whichever one is still up.
	 */
	let closeActiveHoverPreview: (() => void) | null = null;
	let chatMenuOpen = false;
</script>

<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { visibleControls } from '$lib/stores';
	import { toast } from 'svelte-sonner';
	import dayjs, { getDayjsLocale } from '$lib/dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	import type { ChatParticipant } from '$lib/apis/folders';
	import { goto, invalidate, invalidateAll } from '$app/navigation';
	import { navigating, page } from '$app/stores';
	import { onMount, getContext, createEventDispatcher, tick } from 'svelte';
	import { LinkPreview } from 'bits-ui';
	import { readable, type Readable } from 'svelte/store';
	import CheckIcon from '$lib/components/icons/Check.svelte';
	import {
		archiveChatById,
		cloneChatById,
		deleteChatById,
		getAllTags,
		getChatById,
		getChatListByTagName,
		markChatUnreadById,
		updateChatById,
		updateChatFolderIdById
	} from '$lib/apis/chats';
	import {
		activeChatTabId,
		chatTabRequest,
		openEmbeddedChatIds,
		selectedFolder,
		chatId,
		folders,
		pinnedChats,
		chatTitle as _chatTitle,
		mobile,
		showSidebar,
		tags,
		settings,
		user
	} from '$lib/stores';
	import {
		refreshChatList,
		refreshFolderChatLists,
		refreshSidebar,
		removeChats,
		setChatsArchived,
		setChatTitle
	} from '$lib/stores/chatList';
	import { updateFolderChatLists } from '$lib/stores/folderStates';
	import { getCachedChat, pendingChatRequest, requestChat } from '$lib/stores/chatCache';
	import { closeChatTabs } from '$lib/stores/chatViewStates';

	import ChatMenu from './ChatMenu.svelte';
	import DeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import ShareChatModal from '$lib/components/chat/ShareChatModal.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import DragGhost from '$lib/components/common/DragGhost.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ChatHoverPreview from './ChatHoverPreview.svelte';
	import ChatParticipants from '$lib/components/common/ChatParticipants.svelte';
	import ChatIcon from './icons/Chat.svelte';
	import ChatBubbleOval from '$lib/components/icons/ChatBubbleOval.svelte';
	import MoreHorizontalIcon from './icons/MoreHorizontal.svelte';
	import SparklesIcon from './icons/Sparkles.svelte';
	import ArchiveBoxIcon from '$lib/components/icons/ArchiveBox.svelte';
	import GarbageBinIcon from '$lib/components/icons/GarbageBin.svelte';
	import { generateTitle } from '$lib/apis';
	import { createMessagesList } from '$lib/utils';
	import { getOutputText } from '$lib/components/chat/Messages/structuredOutput';

	dayjs.extend(relativeTime);

	const i18n = getContext('i18n');

	const dispatch = createEventDispatcher();
	const chatSelection = getContext<
		| {
				ids: Readable<Set<string>>;
				busy: Readable<boolean>;
				setAnchor: (id: string) => void;
				select: (id: string, shift?: boolean) => void;
		  }
		| undefined
	>('sidebar-chat-selection');
	const selectedChatIds = chatSelection?.ids ?? readable(new Set<string>());
	const selectionBusy = chatSelection?.busy ?? readable(false);
	$: selecting = $selectedChatIds.size > 0;
	$: multiSelected = $selectedChatIds.has(id);
	$: if (selecting) openPreview = false;

	export let className = '';

	export let id;
	export let title;
	/** The folder the chat is in, when it is listed under one. */
	export let folderId: string | null = null;
	export let createdAt: number | null = null;
	export let updatedAt: number | null = null;
	export let lastReadAt: number | null = null;
	export let archived = false;
	export let active = false;
	export let pendingApproval = false;

	export let selected = false;
	export let shiftKey = false;
	/** Shows a chat icon, for lists that mix chats with other items. */
	export let showIcon = false;
	export let readonly = false;
	export let canMove = false;
	export let canRename = false;

	export let ownerName: string | null = null;
	export let ownerUserId: string | null = null;
	export let participants: ChatParticipant[] = [];
	export let onReadStateChange: (data: Record<string, unknown>) => void = () => {};

	export let onDragEnd = () => {};

	// Reactive so the label re-renders on language change: the template calls it untracked.
	$: formatTimeAgo = (timestamp: number): string => {
		const now = Date.now();
		const diff = now - timestamp * 1000; // timestamp is in seconds

		const seconds = Math.floor(diff / 1000);
		const minutes = Math.floor(seconds / 60);
		const hours = Math.floor(minutes / 60);
		const days = Math.floor(hours / 24);
		const weeks = Math.floor(days / 7);
		const years = Math.floor(days / 365);

		if (years > 0) return $i18n.t('{{COUNT}}y', { COUNT: years, context: 'time_ago' });
		if (weeks > 0) return $i18n.t('{{COUNT}}w', { COUNT: weeks, context: 'time_ago' });
		if (days > 0) return $i18n.t('{{COUNT}}d', { COUNT: days, context: 'time_ago' });
		if (hours > 0) return $i18n.t('{{COUNT}}h', { COUNT: hours, context: 'time_ago' });
		if (minutes > 0) return $i18n.t('{{COUNT}}m', { COUNT: minutes, context: 'time_ago' });
		return $i18n.t('1m', { context: 'time_ago' });
	};

	let chat = null;

	let mouseOver = false;
	let focusWithin = false;
	let menuOpen = false;
	let openPreview = false;
	let activeProfileId: string | null = null;
	let overflowOpen = false;

	$: if (activeProfileId || overflowOpen) openPreview = false;

	const closeHoverPreview = () => {
		if (openPreview) {
			openPreview = false;
		}
	};

	$: if (openPreview && closeActiveHoverPreview !== closeHoverPreview) {
		closeActiveHoverPreview?.();
		closeActiveHoverPreview = closeHoverPreview;
	}

	// Local state: tracks the last updatedAt seen while the user was viewing
	// this chat.  Survives prop refreshes from sidebar data re-fetches that
	// would overwrite the `lastReadAt` prop with a stale server value.
	let viewedAt: number | null = null;

	$: if (id === $chatId || id === $activeChatTabId) {
		viewedAt = updatedAt ?? Date.now() / 1000;
	}

	$: effectiveReadAt = Math.max(lastReadAt ?? 0, viewedAt ?? 0) || null;

	$: unread =
		id !== $chatId &&
		!active &&
		(effectiveReadAt === null || (updatedAt !== null && updatedAt > effectiveReadAt));
	$: showInlineActions =
		id === $chatId ||
		confirmEdit ||
		mouseOver ||
		focusWithin ||
		menuOpen ||
		selected ||
		multiSelected;
	// The row clicked shows at once; the chat being left does not stay beside it.
	$: current =
		!$navigating?.to?.params?.folderId &&
		($pendingChatRequest && $pendingChatRequest.id === $page.params.id
			? id === $page.params.id
			: (id === $chatId && !$selectedFolder) || id === $activeChatTabId);
	// app.css insets chat rows further than other sidebar rows; beside those, start where they do.
	$: chatItemClass = ` w-full flex justify-between rounded-xl px-2 py-1.5 ${showIcon ? 'ps-2!' : ''} ${
		current || confirmEdit
			? ($settings?.highContrastMode ?? false)
				? 'bg-base-1000/[0.035] dark:bg-base-0/[0.06] selected'
				: 'bg-base-1000/[0.035] dark:bg-base-0/[0.045] selected'
			: selected || multiSelected
				? ($settings?.highContrastMode ?? false)
					? 'bg-base-1000/[0.035] dark:bg-base-0/[0.055] selected'
					: 'bg-base-1000/[0.035] dark:bg-base-0/[0.045] selected'
				: $mobile
					? ''
					: ' hover:bg-base-100 dark:hover:bg-base-900 group-hover:bg-base-100 dark:group-hover:bg-base-900'
	}  whitespace-nowrap text-ellipsis transition`;

	const selectChatHandler = (event?: MouseEvent) => {
		openPreview = false;
		if (event && chatSelection && !event.metaKey && !event.ctrlKey && !event.altKey) {
			if (event.shiftKey || selecting) {
				event.preventDefault();
				event.stopPropagation();
				if (!readonly) chatSelection.select(id, event.shiftKey);
				return;
			}
			chatSelection.setAnchor(id);
		}
		dispatch('select');

		// Optimistically mark as read in UI when clicked
		unread = false;
		lastReadAt = Date.now() / 1000;

		if ($mobile) {
			event?.preventDefault();
			void goto(`/c/${id}`);
			showSidebar.set(false);
		} else if (
			// On its folder's page, the chat opens as a tab there instead of leaving the folder.
			folderId &&
			!$chatId &&
			$selectedFolder?.id === folderId &&
			!event?.metaKey &&
			!event?.ctrlKey &&
			!event?.altKey &&
			!event?.shiftKey
		) {
			event?.preventDefault();
			chatTabRequest.set({ folderId, chatId: id });
		}
	};

	// The press comes before the click that opens the chat.
	const pressChatHandler = (event: PointerEvent) => {
		if (event.pointerType !== 'mouse' || event.button !== 0 || selecting) return;
		if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
		if (id === $chatId || $openEmbeddedChatIds.has(id) || getCachedChat(id)) return;
		void requestChat(id);
	};

	const renameChatFromDoubleClick = async (e: MouseEvent) => {
		if ((readonly && !canRename) || selecting || e.shiftKey) return;
		e.preventDefault();
		e.stopPropagation();

		doubleClicked = true;
		renameHandler();
	};

	const loadChat = async () => {
		if (!chat) {
			draggable = false;
			chat = await getChatById(getAccessToken(), id);
			draggable = true;
		}
	};

	const markUnreadHandler = async () => {
		const res = await markChatUnreadById(getAccessToken(), id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (!res) return;

		viewedAt = null;
		lastReadAt = res.last_read_at ?? 0;
		onReadStateChange(res);
	};

	let showShareChatModal = false;
	let confirmEdit = false;
	let menuButtonElement: HTMLButtonElement;

	let chatTitle = '';

	const editChatTitle = async (id, title) => {
		title = title?.trim();
		if (!title) {
			toast.error($i18n.t('Title cannot be an empty string.'));
		} else {
			const res = await updateChatById(getAccessToken(), id, {
				title: title
			}).catch((error) => {
				toast.error(`${error}`);
				return null;
			});
			if (!res) return;
			setChatTitle(id, title);

			if (id === $chatId) {
				_chatTitle.set(title);
			}

			await refreshSidebar(getAccessToken());

			dispatch('change');
		}
	};

	const cloneChatHandler = async (id) => {
		if (!($user?.role === 'admin' || ($user?.permissions?.chat?.import ?? true))) {
			toast.error($i18n.t('Access prohibited'));
			return;
		}

		const res = await cloneChatById(
			getAccessToken(),
			id,
			$i18n.t('Clone of {{TITLE}}', {
				TITLE: title
			})
		).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			goto(`/c/${res.id}`);

			await refreshSidebar(getAccessToken());
		}
	};

	const refreshAfterChange = async (
		folderId: string | null = null,
		removed = false,
		updateChatList: () => Promise<unknown> = () =>
			refreshChatList(getAccessToken(), { refreshPinned: true })
	) => {
		const restoreFocus =
			document.activeElement === document.body || itemElement?.contains(document.activeElement);
		const items = Array.from(document.querySelectorAll<HTMLElement>('[data-sidebar-chat-id]'));
		const index = items.indexOf(itemElement);
		const neighbors = [...items.slice(index + 1), ...items.slice(0, index).reverse()].map(
			(element) => `sidebar-chat-menu-${element.dataset.sidebarChatId}`
		);

		await Promise.all([
			updateChatList(),
			refreshFolderChatLists(null),
			refreshFolderChatLists(),
			getAllTags(getAccessToken()).then((value) => tags.set(value))
		]);
		await tick();
		if (!restoreFocus || document.activeElement !== document.body) return;

		if (removed && itemElement?.isConnected) {
			document.getElementById(`sidebar-chat-menu-${id}`)?.focus();
			return;
		}

		const fallback = folderId
			? 'sidebar-folders-button'
			: $pinnedChats.some((chat) => chat.id === id)
				? 'sidebar-pinned-button'
				: 'sidebar-chats-button';
		let target = removed
			? neighbors.map((id) => document.getElementById(id)).find(Boolean)
			: document.getElementById(`sidebar-chat-menu-${id}`);
		const folderList: { id: string; parent_id: string | null }[] = $folders;
		while (!target && folderId) {
			target = document.getElementById(`folder-${folderId}-expand-button`);
			folderId = folderList.find((folder) => folder.id === folderId)?.parent_id ?? null;
		}
		(target ?? document.getElementById(fallback))?.focus();
	};

	let deleting = false;

	const deleteChatHandler = async (id) => {
		if (deleting) return;
		deleting = true;

		const res = await deleteChatById(getAccessToken(), id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			updateFolderChatLists({ id }, undefined, true);
			closeChatTabs(id);
			if ($chatId === id) {
				await goto('/');

				await chatId.set('');
				await tick();
			}

			await refreshAfterChange(null, true, () => removeChats(getAccessToken(), [id]));
		}

		deleting = false;
	};

	let archiving = false;

	const archiveChatHandler = async (id) => {
		if (archiving) return;
		archiving = true;

		try {
			// The endpoint toggles, so an archived chat (shown under Archived or All) is unarchived.
			const res = await archiveChatById(getAccessToken(), id);
			if (!res) throw new Error('Failed to archive chat');
			updateFolderChatLists({ id }, undefined, true);

			if (res.archived && $chatId === id) {
				await goto('/');
				chatId.set('');
			}

			await refreshAfterChange(null, true, () =>
				setChatsArchived(getAccessToken(), [{ id, archived: !!res.archived, pinned: !!res.pinned }])
			);
			toast.success(res.archived ? $i18n.t('Chat archived.') : $i18n.t('Chat unarchived.'));
		} catch (error) {
			console.error('Error archiving chat:', error);
			toast.error($i18n.t('Failed to archive chat.'));
		} finally {
			archiving = false;
		}
	};

	const moveChatHandler = async (chatId, folderId) => {
		if (chatId) {
			const res = await updateChatFolderIdById(getAccessToken(), chatId, folderId).catch(
				(error) => {
					toast.error(`${error}`);
					return null;
				}
			);

			if (res) {
				updateFolderChatLists(res, folderId);
				await refreshAfterChange(folderId);

				toast.success($i18n.t('Chat moved successfully'));
			}
		} else {
			toast.error($i18n.t('Failed to move chat'));
		}
	};

	let itemElement: HTMLDivElement;

	let generating = false;

	let ignoreBlur = false;
	let doubleClicked = false;

	let dragged = false;
	let x = 0;
	let y = 0;

	const onDragStart = (event) => {
		event.stopPropagation();
		openPreview = false;

		event.dataTransfer.setDragImage(invisibleDragImage, 0, 0);

		// Set the data to be transferred
		event.dataTransfer.setData(
			'text/plain',
			JSON.stringify({
				type: 'chat',
				id: id
			})
		);
		event.dataTransfer.setData('application/x-open-webui-drag', '');
		event.dataTransfer.setData('application/x-open-webui-chat', id);

		dragged = true;
		itemElement.style.opacity = '0.5'; // Optional: Visual cue to show it's being dragged
	};

	const onDrag = (event) => {
		event.stopPropagation();

		x = event.clientX;
		y = event.clientY;
	};

	const onDragEndHandler = (event) => {
		event.stopPropagation();

		itemElement.style.opacity = '1'; // Reset visual cue after drag
		dragged = false;

		onDragEnd(event);
	};

	const onClickOutside = (event) => {
		if (!itemElement.contains(event.target)) {
			if (confirmEdit) {
				if (chatTitle !== title) {
					editChatTitle(id, chatTitle);
				}

				confirmEdit = false;
				chatTitle = '';
			}
		}
	};

	onMount(() => {
		const el = itemElement;
		if (!el) return;

		document.addEventListener('click', onClickOutside, true);
		el.addEventListener('dragstart', onDragStart);
		el.addEventListener('drag', onDrag);
		el.addEventListener('dragend', onDragEndHandler);

		return () => {
			document.removeEventListener('click', onClickOutside, true);
			el.removeEventListener('dragstart', onDragStart);
			el.removeEventListener('drag', onDrag);
			el.removeEventListener('dragend', onDragEndHandler);

			if (closeActiveHoverPreview === closeHoverPreview) {
				closeActiveHoverPreview = null;
			}
			if (menuOpen) chatMenuOpen = false;
		};
	});

	let showDeleteConfirm = false;

	const chatTitleInputKeydownHandler = async (e: KeyboardEvent) => {
		// Let Enter and Escape finish IME composition without saving or cancelling the rename.
		if (e.isComposing || e.keyCode === 229) {
			return;
		}

		if (e.key === 'Enter') {
			e.preventDefault();

			if (chatTitle !== title) {
				editChatTitle(id, chatTitle);
			}
		}

		if (e.key === 'Enter' || e.key === 'Escape') {
			e.preventDefault();
			confirmEdit = false;
			chatTitle = '';
			await tick();
			menuButtonElement?.focus();
		}
	};

	const renameHandler = async () => {
		chatTitle = title;
		confirmEdit = true;
		openPreview = false;

		await tick();

		setTimeout(() => {
			const input = document.getElementById(`chat-title-input-${id}`);
			if (input) {
				input.focus();
				input.select();
			}
		}, 0);
	};

	const generateTitleHandler = async () => {
		generating = true;
		chat = await getChatById(getAccessToken(), id);

		const chatContent = chat.chat;

		// Build the active branch message list from the history tree.
		// Fallback to the legacy flat messages array for older chats
		// that haven't been migrated to the tree structure yet.
		const history = chatContent?.history;
		let messages = [];
		if (history?.messages && history?.currentId) {
			messages = createMessagesList(history, history.currentId).map((message: any) => ({
				role: message.role,
				content: getOutputText(message.output) || message.content || ''
			}));
		} else {
			messages = (chatContent?.messages ?? []).map((message: any) => ({
				role: message.role,
				content: getOutputText(message.output) || message.content || ''
			}));
		}

		// Resolve the model from the most recent assistant message in the
		// active branch. This avoids using the stale top-level `models`
		// array which may reference a model from an older edit.
		let model = '';

		// For the active chat, prefer the live dropdown selection.
		if (id === $chatId) {
			try {
				model = JSON.parse(sessionStorage.selectedModels || '[]').find((m) => m) ?? '';
			} catch {}
		}

		if (history?.messages && history?.currentId) {
			let currentId = history.currentId;
			const seen = new Set<string>();
			while (currentId && !seen.has(currentId)) {
				seen.add(currentId);
				const msg = history.messages[currentId];
				if (!msg) break;
				if (msg.role === 'assistant' && msg.model && (!model || msg.model === model)) {
					model = msg.selectedModelId ?? msg.model;
					break;
				}
				currentId = msg.parentId;
			}
		}

		// Fallback to top-level models if no model was found in the history
		if (!model) {
			model = chatContent?.models?.at(0) ?? '';
		}

		chatTitle = '';

		const generatedTitle = await generateTitle(getAccessToken(), model, messages).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (generatedTitle) {
			if (generatedTitle !== title) {
				editChatTitle(id, generatedTitle);
			}

			confirmEdit = false;
		} else {
			chatTitle = title;
		}

		generating = false;
	};
</script>

{#snippet chatItemContent()}
	{#if pendingApproval || active || unread || showIcon}
		<div class="shrink-0 self-center {showIcon ? 'pe-2.5' : 'pe-2'}">
			<div class="{showIcon ? 'size-3.5' : 'size-3'} flex items-center justify-center">
				{#if pendingApproval}
					<div
						class="size-1.5 bg-yellow-500 rounded-full"
						role="status"
						aria-label={$i18n.t('Waiting for approval')}
						title={$i18n.t('Waiting for approval')}
					></div>
				{:else if active}
					<Spinner className="size-3" />
				{:else if unread}
					<div class="size-1.5 bg-sky-500 rounded-full"></div>
				{:else}
					<ChatBubbleOval className="size-3.5" strokeWidth="1.5" />
				{/if}
			</div>
		</div>
	{/if}

	<!-- Room for the actions sits outside the dir="auto" title, so it stays on the UI's end side. -->
	<div
		class="flex self-center flex-1 w-full min-w-0 {($mobile || showInlineActions) &&
		(!readonly || canRename) &&
		!selecting
			? 'pe-12'
			: ''}"
	>
		<div
			dir="auto"
			class="[text-align:match-parent] self-center overflow-hidden w-full h-5 truncate {unread
				? 'font-normal text-base-800 dark:text-base-200'
				: ''}"
		>
			{title}
		</div>
	</div>

	{#if updatedAt ?? createdAt}
		<span id="sidebar-chat-time-{id}" class="sr-only">
			{dayjs(((updatedAt ?? createdAt) as number) * 1000)
				.locale(getDayjsLocale($i18n.language))
				.fromNow()}
		</span>
	{/if}

	<!-- Time ago indicator -->
	{#if (updatedAt ?? createdAt) && !showInlineActions && !($mobile && (!readonly || canRename))}
		<div
			class="shrink-0 self-center text-[0.625rem] text-base-400 dark:text-base-500 ps-2"
			aria-hidden="true"
		>
			{formatTimeAgo((updatedAt ?? createdAt) as number)}
		</div>
	{/if}
{/snippet}

{#if showShareChatModal}
	<ShareChatModal bind:show={showShareChatModal} chatId={id} />
{/if}

{#if showDeleteConfirm}
	<DeleteConfirmDialog
		bind:show={showDeleteConfirm}
		title={$i18n.t('Delete chat?')}
		on:confirm={() => {
			deleteChatHandler(id);
		}}
	>
		<div class=" text-sm text-base-500 flex-1 line-clamp-3">
			{$i18n.t('This will delete')} <span class="  font-normal">{title}</span>.
		</div>
	</DeleteConfirmDialog>
{/if}

{#if dragged && x && y}
	<DragGhost {x} {y}>
		<div
			class="w-fit max-w-40 rounded-lg bg-base-0/95 px-2.5 py-1.5 text-xs text-base-600 shadow-sm ring-1 ring-base-1000/5 dark:bg-base-850/95 dark:text-base-300 dark:ring-base-0/10"
		>
			<div class="flex items-center gap-1.5">
				<ChatIcon className="size-3.5 shrink-0" strokeWidth="1.5" />
				<div class="min-w-0 truncate">
					{title}
				</div>
			</div>
		</div>
	</DragGhost>
{/if}

<!-- svelte-ignore a11y-no-static-element-interactions -->
<div
	id="sidebar-chat-group"
	data-sidebar-chat-id={id}
	data-sidebar-chat-readonly={readonly}
	bind:this={itemElement}
	class=" w-full {className} relative group"
	draggable={!confirmEdit && (!readonly || canMove) && !selecting}
	on:mouseenter={() => {
		mouseOver = true;
	}}
	on:mouseleave={() => {
		mouseOver = false;
	}}
	on:focusin={() => {
		focusWithin = true;
	}}
	on:focusout={() => {
		focusWithin = false;
	}}
>
	{#if confirmEdit}
		<div
			id="sidebar-chat-item"
			class=" w-full flex justify-between rounded-xl px-2 py-1.5 {id === $chatId || confirmEdit
				? ($settings?.highContrastMode ?? false)
					? 'bg-base-1000/[0.035] dark:bg-base-0/[0.06] selected'
					: 'bg-base-1000/[0.035] dark:bg-base-0/[0.045] selected'
				: selected || multiSelected
					? ($settings?.highContrastMode ?? false)
						? 'bg-base-1000/[0.035] dark:bg-base-0/[0.055] selected'
						: 'bg-base-1000/[0.035] dark:bg-base-0/[0.045] selected'
					: 'hover:bg-base-100 dark:hover:bg-base-900 group-hover:bg-base-100 dark:group-hover:bg-base-900'}  whitespace-nowrap text-ellipsis relative transition {generating
				? 'cursor-not-allowed'
				: ''}"
		>
			<input
				aria-label={$i18n.t('Rename')}
				id="chat-title-input-{id}"
				bind:value={chatTitle}
				class=" bg-transparent w-full outline-hidden me-10"
				placeholder={generating ? $i18n.t('Generating...') : ''}
				disabled={generating}
				on:keydown={chatTitleInputKeydownHandler}
				on:blur={async (e) => {
					if (doubleClicked) {
						e.preventDefault();
						e.stopPropagation();

						await tick();
						setTimeout(() => {
							const input = document.getElementById(`chat-title-input-${id}`);
							if (input) input.focus();
						}, 0);

						doubleClicked = false;
						return;
					}
				}}
			/>
		</div>
	{:else}
		<div id="sidebar-chat-item" class={chatItemClass}>
			{#if selecting}
				<button
					type="button"
					role="checkbox"
					aria-checked={multiSelected}
					disabled={readonly || $selectionBusy}
					aria-label={$i18n.t('Select {{name}}', { name: title })}
					class="me-2 flex size-3.5 shrink-0 self-center items-center justify-center rounded border disabled:opacity-40 {multiSelected
						? 'border-base-900 bg-base-900 text-base-0 dark:border-base-200 dark:bg-base-200 dark:text-base-900'
						: 'border-base-300 dark:border-base-600'}"
					on:click|stopPropagation={(event) => chatSelection?.select(id, event.shiftKey)}
				>
					{#if multiSelected}<CheckIcon className="size-2.5" strokeWidth="2" />{/if}
				</button>
			{/if}
			{#if ownerUserId || participants.length > 1}
				<div class="flex items-center self-center shrink-0 me-2">
					<ChatParticipants
						{participants}
						owner={ownerUserId ? { id: ownerUserId, name: ownerName } : null}
						avatarClass="size-3.5"
						bind:activeProfileId
						bind:overflowOpen
					/>
				</div>
			{/if}
			{#if $mobile}
				<a
					class="flex min-w-0 flex-1 items-center"
					href="/c/{id}"
					aria-label={chatTitle || title}
					aria-describedby={(updatedAt ?? createdAt) ? `sidebar-chat-time-${id}` : undefined}
					aria-current={id === $chatId ? 'page' : undefined}
					on:click={selectChatHandler}
					draggable="false"
				>
					{@render chatItemContent()}
				</a>
			{:else}
				<LinkPreview.Root
					openDelay={300}
					closeDelay={0}
					disabled={confirmEdit ||
						dragged ||
						selecting ||
						shiftKey ||
						!($settings?.chatHoverPreview ?? true)}
					bind:open={openPreview}
					onOpenChange={(open) => {
						if (open && chatMenuOpen) {
							openPreview = false;
						} else if (open) {
							activeProfileId = null;
							overflowOpen = false;
						}
					}}
				>
					<LinkPreview.Trigger
						class="flex min-w-0 flex-1 -my-1.5 py-1.5 items-center"
						href="/c/{id}"
						data-sveltekit-keepfocus
						aria-label={chatTitle || title}
						aria-describedby={(updatedAt ?? createdAt) ? `sidebar-chat-time-${id}` : undefined}
						aria-current={id === $chatId ? 'page' : undefined}
						onpointerdown={pressChatHandler}
						onclick={selectChatHandler}
						ondblclick={renameChatFromDoubleClick}
						draggable="false"
					>
						{#snippet child({ props })}
							<a
								{...props}
								role={undefined}
								aria-haspopup={undefined}
								aria-expanded={undefined}
								aria-controls={undefined}
							>
								{@render chatItemContent()}
							</a>
						{/snippet}
					</LinkPreview.Trigger>

					<ChatHoverPreview
						chatId={id}
						title={chatTitle || title}
						{openPreview}
						side="right"
						align="center"
					/>
				</LinkPreview.Root>
			{/if}
		</div>
	{/if}

	{#if (!readonly || (canRename && !confirmEdit)) && !selecting}
		<div
			id="sidebar-chat-item-menu"
			class="{$mobile
				? 'selected'
				: showInlineActions
					? 'selected'
					: 'hover-reveal'} absolute {className === 'pe-2'
				? 'end-[0.5rem]'
				: 'end-1'} inset-y-0 me-1.5 flex items-center"
		>
			{#if confirmEdit}
				<div
					class="flex self-center items-center space-x-1.5 z-10 translate-y-[0.5px] -translate-x-[0.5px]"
				>
					<Tooltip content={$i18n.t('Generate')}>
						<button
							aria-label={$i18n.t('Generate')}
							class="flex size-5 items-center justify-center self-center dark:hover:text-base-0 transition disabled:cursor-not-allowed"
							id="generate-title-button"
							disabled={generating}
							on:click={() => {
								generateTitleHandler();
							}}
						>
							<SparklesIcon strokeWidth="1.5" />
						</button>
					</Tooltip>
				</div>
			{:else if !readonly && shiftKey && mouseOver}
				<div class=" flex items-center self-center space-x-1.5">
					{#if $visibleControls['chat.archive']}
						<Tooltip
							content={archived ? $i18n.t('Unarchive') : $i18n.t('Archive')}
							className="flex items-center"
						>
							<button
								aria-label={archived ? $i18n.t('Unarchive') : $i18n.t('Archive')}
								class="flex size-5 items-center justify-center self-center dark:hover:text-base-0 transition disabled:cursor-not-allowed"
								disabled={archiving}
								on:click={() => {
									archiveChatHandler(id);
								}}
								type="button"
							>
								<ArchiveBoxIcon className="size-3.5" strokeWidth="1.7" />
							</button>
						</Tooltip>
					{/if}

					{#if $user?.role === 'admin' || ($user?.permissions?.chat?.delete ?? true)}
						<Tooltip content={$i18n.t('Delete')}>
							<button
								aria-label={$i18n.t('Delete')}
								class=" self-center dark:hover:text-base-0 transition disabled:cursor-not-allowed"
								disabled={deleting}
								on:click={() => {
									deleteChatHandler(id);
								}}
								type="button"
							>
								<GarbageBinIcon className="size-3.5" strokeWidth="1.7" />
							</button>
						</Tooltip>
					{/if}
				</div>
			{:else}
				<div class="flex self-center z-10 items-end">
					<ChatMenu
						{readonly}
						{archived}
						chatId={id}
						inFolder={!!folderId}
						cloneChatHandler={() => {
							cloneChatHandler(id);
						}}
						shareHandler={() => {
							showShareChatModal = true;
						}}
						{moveChatHandler}
						archiveChatHandler={() => {
							archiveChatHandler(id);
						}}
						{renameHandler}
						deleteHandler={() => {
							showDeleteConfirm = true;
						}}
						{markUnreadHandler}
						onOpen={() => {
							menuOpen = true;
							chatMenuOpen = true;
							closeActiveHoverPreview?.();
							dispatch('select');
						}}
						onClose={() => {
							menuOpen = false;
							chatMenuOpen = false;
							dispatch('unselect');
						}}
						onPinChange={(chat) => refreshAfterChange(chat.pinned ? null : chat.folder_id)}
					>
						<button
							type="button"
							bind:this={menuButtonElement}
							id="sidebar-chat-menu-{id}"
							name="sidebar-chat-menu"
							aria-label={$i18n.t('More')}
							class="flex {($settings?.highContrastMode ?? false)
								? 'size-6'
								: 'size-5'} items-center justify-center self-center dark:hover:text-base-0 transition m-0"
						>
							<MoreHorizontalIcon className="size-3.5" strokeWidth="2" />
						</button>
					</ChatMenu>
				</div>
			{/if}
		</div>
	{/if}
</div>
