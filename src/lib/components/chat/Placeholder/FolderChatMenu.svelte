<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, tick } from 'svelte';
	import { goto } from '$app/navigation';
	import { toast } from 'svelte-sonner';
	import { chatId, user, tags } from '$lib/stores';
	import {
		archiveChatById,
		cloneChatById,
		deleteChatById,
		getAllTags,
		markChatUnreadById,
		updateChatFolderIdById
	} from '$lib/apis/chats';
	import {
		refreshChatList,
		refreshFolderChatLists,
		removeChats,
		setChatsArchived
	} from '$lib/stores/chatList';
	import { updateFolderChatLists } from '$lib/stores/folderStates';
	import type { WorkspaceChat } from '$lib/utils/folders';
	import ChatMenu from '$lib/components/layout/Sidebar/ChatMenu.svelte';
	import MoreHorizontalIcon from '$lib/components/layout/Sidebar/icons/MoreHorizontal.svelte';
	import DeleteConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import ShareChatModal from '$lib/components/chat/ShareChatModal.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let chat: WorkspaceChat;
	/** Start renaming the chat inline in its row. */
	export let onRename: () => void = () => {};
	/** Reload the folder view after a change. */
	export let onChange: () => Promise<void> = async () => {};
	export let open = false;

	let showShare = false;
	let showDelete = false;
	// One menu per row, so the dialogs mount on first use.
	let shareMounted = false;
	let deleteMounted = false;
	let busy = false;
	let menuButtonElement: HTMLButtonElement;

	// Same actions as the sidebar chat item, refreshing this view and the sidebar after each.
	async function run<T>(
		action: () => Promise<T | null>,
		removed = false,
		updateChatList: (result: T) => Promise<unknown> = () =>
			refreshChatList(getAccessToken(), { refreshPinned: true })
	) {
		if (busy) return;
		busy = true;
		const menus = Array.from(document.getElementsByName('folder-chat-menu'));
		const index = menus.indexOf(menuButtonElement);
		const neighbors = [...menus.slice(index + 1), ...menus.slice(0, index).reverse()].map(
			(button) => button.id
		);
		try {
			const result = await action();
			if (result === null) return;
			if (removed) {
				updateFolderChatLists({ id: chat.id }, undefined, true);
				if ($chatId === chat.id) {
					await goto('/');
					chatId.set('');
					await tick();
				}
			}
			await Promise.all([
				updateChatList(result),
				refreshFolderChatLists(null),
				refreshFolderChatLists(),
				getAllTags(getAccessToken()).then((value) => tags.set(value)),
				onChange()
			]);
			busy = false;
			await tick();
			if (document.activeElement === document.body) {
				[`folder-chat-menu-${chat.id}`, ...neighbors]
					.map((id) => document.getElementById(id))
					.find(Boolean)
					?.focus();
			}
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			busy = false;
		}
	}

	const clone = () =>
		run(async () => {
			if (!($user?.role === 'admin' || ($user?.permissions?.chat?.import ?? true))) {
				toast.error($i18n.t('Access prohibited'));
				return null;
			}
			const res = await cloneChatById(
				getAccessToken(),
				chat.id,
				$i18n.t('Clone of {{TITLE}}', { TITLE: chat.title })
			);
			if (res) void goto(`/c/${res.id}`);
			return res;
		});

	const archive = () =>
		run(
			async () => {
				const res = await archiveChatById(getAccessToken(), chat.id);
				if (!res) {
					toast.error($i18n.t('Failed to archive chat.'));
					return null;
				}
				toast.success(res.archived ? $i18n.t('Chat archived.') : $i18n.t('Chat unarchived.'));
				return res;
			},
			true,
			(res) =>
				setChatsArchived(getAccessToken(), [
					{ id: chat.id, archived: !!res.archived, pinned: !!res.pinned }
				])
		);

	const remove = () =>
		run(
			() => deleteChatById(getAccessToken(), chat.id),
			true,
			() => removeChats(getAccessToken(), [chat.id])
		);

	const move = (id: string, folderId: string | null) =>
		run(async () => {
			const res = await updateChatFolderIdById(getAccessToken(), id, folderId);
			if (res) {
				updateFolderChatLists(res, folderId);
				toast.success($i18n.t('Chat moved successfully'));
			}
			return res;
		});

	const markUnread = () =>
		run(async () => {
			const res = await markChatUnreadById(getAccessToken(), chat.id);
			if (res) updateFolderChatLists({ id: chat.id, last_read_at: res.last_read_at ?? 0 });
			return res;
		});
</script>

{#if shareMounted}
	<ShareChatModal bind:show={showShare} chatId={chat.id} />
{/if}

{#if deleteMounted}
	<DeleteConfirmDialog bind:show={showDelete} title={$i18n.t('Delete chat?')} on:confirm={remove}>
		<div class="flex-1 line-clamp-3 text-sm text-base-500">
			{$i18n.t('This will delete')} <span class="font-normal">{chat.title}</span>.
		</div>
	</DeleteConfirmDialog>
{/if}

<ChatMenu
	readonly={chat.user_id !== $user?.id}
	chatId={chat.id}
	inFolder={true}
	cloneChatHandler={clone}
	shareHandler={async () => {
		shareMounted = true;
		await tick();
		showShare = true;
	}}
	moveChatHandler={move}
	archiveChatHandler={archive}
	renameHandler={onRename}
	deleteHandler={async () => {
		deleteMounted = true;
		await tick();
		showDelete = true;
	}}
	markUnreadHandler={markUnread}
	onOpen={() => (open = true)}
	onClose={() => (open = false)}
	onPinChange={() => onChange()}
>
	<button
		bind:this={menuButtonElement}
		type="button"
		id="folder-chat-menu-{chat.id}"
		name="folder-chat-menu"
		aria-label={$i18n.t('More')}
		class="flex size-5 items-center justify-center rounded-md text-base-400 transition hover:text-base-700 dark:text-base-500 dark:hover:text-base-0"
		disabled={busy}
	>
		<MoreHorizontalIcon className="size-3.5" strokeWidth="2" />
	</button>
</ChatMenu>
