<script lang="ts">
	import { createEventDispatcher, getContext } from 'svelte';
	import { get } from 'svelte/store';
	import { toast } from 'svelte-sonner';
	import { WEBUI_API_BASE_URL } from '$lib/constants';

	import { formatFileSize, resourceLink, safeLinkUrl } from '$lib/utils';
	import { resolveMachineTarget } from '$lib/apis/machines';
	import { getAccessToken } from '$lib/stores/session';
	import { machineIdOf } from '$lib/utils/machines';
	import { isSavedChatId } from '$lib/utils/chatId';
	import { getChatContext } from '$lib/components/chat/context';
	import type { AppLayoutContext } from '$lib/types';
	import {
		embed,
		machines,
		settings,
		showEmbeds,
		showFileNavPath,
		showTabs,
		user
	} from '$lib/stores';

	import FileItemModal from './FileItemModal.svelte';
	import GarbageBin from '../icons/GarbageBin.svelte';
	import Spinner from './Spinner.svelte';
	import ExclamationCircle from '../icons/ExclamationCircle.svelte';
	import Tooltip from './Tooltip.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	const i18n = getContext('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');
	const { chatId: activeChatId, getModelId } = getChatContext();
	const dispatch = createEventDispatcher();

	export let className = 'w-60';
	export let colorClassName =
		'bg-base-0 dark:bg-base-850 border border-base-50/30 dark:border-base-800/30';
	export let url: string | null = null;

	export let dismissible = false;
	export let modal = false;
	/** The chat the file opens in a tab beside, instead of in the modal. */
	export let chatId: string | null = null;
	/** Anything more the file's tab needs. */
	export let tabOptions: Record<string, any> = {};
	export let loading = false;

	export let item: any = null;
	export let edit = false;
	export let small = false;

	export let name: string;
	export let type: string;
	export let size: number;

	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import { fileIconName } from '$lib/components/chat/FileNav/fileIcon';
	import DocumentPage from '../icons/DocumentPage.svelte';
	import Database from '../icons/Database.svelte';
	import PageEdit from '../icons/PageEdit.svelte';
	import Canvas from '../icons/Canvas.svelte';
	import Cube from '../icons/Cube.svelte';
	import ChatBubble from '../icons/ChatBubble.svelte';
	import Folder from '../icons/Folder.svelte';
	let showModal = false;
	$: failed = item?.status === 'error';

	// Where there are no chat tabs to browse it in
	const canOpenKnowledge = () =>
		!modal &&
		item?.type === 'collection' &&
		!!item.id &&
		!!appLayout?.openPageTab &&
		($user?.role === 'admin' || !!$user?.permissions?.workspace?.knowledge);

	const decodeString = (str: string) => {
		try {
			return decodeURIComponent(str);
		} catch (e) {
			return str;
		}
	};

	const openInTab = () => {
		const id = item?.type === 'file' ? item.id : null;
		const knowledgeId = item?.type === 'collection' ? item.id : null;
		const content = item?.file?.data?.content ?? item?.content ?? '';
		const key = item?.id || item?.itemId || item?.url;
		if (chatId === null || !(id || knowledgeId || (key && content))) return false;

		showTabs.set(true);
		showEmbeds.set(true);
		embed.set({
			key,
			file: {
				id: id ?? undefined,
				knowledgeId,
				page: null,
				passages: [],
				content,
				attachment: item,
				...tabOptions
			},
			url: item.url,
			title: decodeString(name ?? ''),
			chatId
		});
		return true;
	};
</script>

{#if item}
	<FileItemModal bind:show={showModal} bind:item {edit} />
{/if}

<div class="relative group {className}">
	<button
		class="flex w-full items-center {colorClassName} {small
			? 'h-8 gap-1.5 rounded-xl px-2.5 text-[0.8125rem] leading-5'
			: 'gap-1 rounded-2xl p-1.5'} text-start"
		type="button"
		on:click={async () => {
			const filesystemPath =
				item?.type === 'filesystem' ? (item.path ?? item.url ?? item.id) : null;

			if (filesystemPath) {
				const selector = machineIdOf(item);
				if (!selector) {
					showFileNavPath.set(filesystemPath);
				} else {
					const effectiveChatId = item?.session_id || chatId || get(activeChatId);
					const savedChatId = isSavedChatId(effectiveChatId) ? effectiveChatId : null;
					const machine = ($machines ?? []).find((entry) => entry.id === selector);
					const target =
						machine?.scope !== 'chat' || savedChatId
							? resolveMachineTarget(selector, $machines ?? [], getAccessToken(), {
									chatId: savedChatId,
									modelId: getModelId?.() ?? null
								})
							: null;
					if (target) showFileNavPath.set({ path: filesystemPath, target });
					else toast.error($i18n.t('Machine unavailable'));
				}
			} else if (['note', 'canvas', 'artifact'].includes(item?.type) && item.id) {
				const href = resourceLink(item.type, item.id);
				if (appLayout?.openPageTab) appLayout.openPageTab({ href, label: name, inSplit: true });
				else window.open(href, '_blank');
			} else if (item?.type === 'collection' && openInTab()) {
				// Browsed beside the chat
			} else if (canOpenKnowledge()) {
				// Opens beside the chat, so the conversation stays readable
				appLayout?.openPageTab?.({
					href: `/workspace/knowledge/${item.id}`,
					label: name,
					inSplit: true
				});
			} else if (item?.file?.data?.content || item?.type === 'file' || item?.content || modal) {
				if (!openInTab()) showModal = !showModal;
			} else {
				if (url) {
					if (type === 'file') {
						if (url.startsWith('http')) {
							window.open(`${url}/content`, '_blank').focus();
						} else {
							window.open(`${WEBUI_API_BASE_URL}/files/${url}/content`, '_blank').focus();
						}
					} else if (safeLinkUrl(url)) {
						window.open(`${url}`, '_blank', 'noopener');
					}
				}
			}

			dispatch('click');
		}}
	>
		{#if !small}
			<div
				class="size-10 shrink-0 flex justify-center items-center bg-base-1000/20 dark:bg-base-0/10 text-white rounded-xl"
			>
				{#if !loading && (type === 'file' || type === 'filesystem')}
					<Icon name={fileIconName(decodeString(name))} class="size-4.5" />
				{:else if !loading}
					<svg
						xmlns="http://www.w3.org/2000/svg"
						viewBox="0 0 24 24"
						fill="currentColor"
						aria-hidden="true"
						class=" size-4.5"
					>
						<path
							fill-rule="evenodd"
							d="M5.625 1.5c-1.036 0-1.875.84-1.875 1.875v17.25c0 1.035.84 1.875 1.875 1.875h12.75c1.035 0 1.875-.84 1.875-1.875V12.75A3.75 3.75 0 0 0 16.5 9h-1.875a1.875 1.875 0 0 1-1.875-1.875V5.25A3.75 3.75 0 0 0 9 1.5H5.625ZM7.5 15a.75.75 0 0 1 .75-.75h7.5a.75.75 0 0 1 0 1.5h-7.5A.75.75 0 0 1 7.5 15Zm.75 2.25a.75.75 0 0 0 0 1.5H12a.75.75 0 0 0 0-1.5H8.25Z"
							clip-rule="evenodd"
						/>
						<path
							d="M12.971 1.816A5.23 5.23 0 0 1 14.25 5.25v1.875c0 .207.168.375.375.375H16.5a5.23 5.23 0 0 1 3.434 1.279 9.768 9.768 0 0 0-6.963-6.963Z"
						/>
					</svg>
				{:else}
					<Spinner />
				{/if}
			</div>
		{:else}
			<div class="shrink-0 text-base-500 dark:text-base-400">
				{#if failed}
					<ExclamationCircle className="size-3.5" />
				{:else if !loading}
					<Tooltip
						content={type === 'collection'
							? $i18n.t('Knowledge Base')
							: type === 'note'
								? $i18n.t('Note')
								: type === 'canvas'
									? $i18n.t('Canvas')
									: type === 'artifact'
										? $i18n.t('Artifact')
										: type === 'chat'
											? $i18n.t('Chat')
											: type === 'folder'
												? $i18n.t('Folder')
												: type === 'file' || type === 'filesystem'
													? $i18n.t('File')
													: $i18n.t('Document')}
						placement="top"
					>
						{#if type === 'collection'}
							<Database className="size-3.5" />
						{:else if type === 'note'}
							<PageEdit className="size-3.5" />
						{:else if type === 'canvas'}
							<Canvas className="size-3.5" />
						{:else if type === 'artifact'}
							<Cube className="size-3.5" />
						{:else if type === 'chat'}
							<ChatBubble className="size-3.5" />
						{:else if type === 'folder'}
							<Folder className="size-3.5" />
						{:else if type === 'file' || type === 'filesystem'}
							<Icon name={fileIconName(decodeString(name))} class="size-3.5" />
						{:else}
							<DocumentPage className="size-3.5" />
						{/if}
					</Tooltip>
				{:else}
					<Spinner className="size-3.5" />
				{/if}
			</div>
		{/if}

		{#if !small}
			<div class="flex flex-col justify-center -space-y-0.5 px-2.5 w-full">
				<div class=" dark:text-base-100 text-sm font-normal line-clamp-1 mb-1">
					{decodeString(name)}
				</div>

				<div
					class=" flex justify-between text-xs line-clamp-1 {($settings?.highContrastMode ?? false)
						? 'text-base-800 dark:text-base-100'
						: 'text-base-500'}"
				>
					{#if type === 'file' || type === 'filesystem'}
						{$i18n.t('File')}
					{:else if type === 'note'}
						{$i18n.t('Note')}
					{:else if type === 'canvas'}
						{$i18n.t('Canvas')}
					{:else if type === 'artifact'}
						{$i18n.t('Artifact')}
					{:else if type === 'chat'}
						{$i18n.t('Chat')}
					{:else if type === 'folder'}
						{$i18n.t('Folder')}
					{:else if type === 'doc'}
						{$i18n.t('Document')}
					{:else if type === 'collection'}
						{$i18n.t('Knowledge Base')}
					{:else}
						<span class=" capitalize line-clamp-1">{type}</span>
					{/if}
					{#if size}
						<span class="capitalize">{formatFileSize(size)}</span>
					{/if}
				</div>
			</div>
		{:else}
			<Tooltip
				content={failed && item.error ? `${decodeString(name)}: ${item.error}` : decodeString(name)}
				className="flex min-w-0 flex-1 overflow-hidden"
				placement="top-start"
			>
				<div class="flex min-w-0 flex-1 items-center overflow-hidden">
					<div class="flex min-w-0 flex-1 items-center justify-between dark:text-base-100">
						<div class="min-w-0 flex-1 truncate pe-1 font-normal">{decodeString(name)}</div>
						{#if failed}
							<div class="max-w-[35%] shrink-0 truncate text-[0.6875rem] text-base-500">
								{$i18n.t('Failed')}
							</div>
						{:else if size}
							<div class="max-w-[35%] shrink-0 truncate text-[0.6875rem] capitalize text-base-500">
								{formatFileSize(size)}
							</div>
						{:else}
							<div class="max-w-[35%] shrink-0 truncate text-[0.6875rem] capitalize text-base-500">
								{#if type === 'collection'}
									{$i18n.t('Knowledge')}
								{:else if type === 'note'}
									{$i18n.t('Note')}
								{:else if type === 'canvas'}
									{$i18n.t('Canvas')}
								{:else if type === 'artifact'}
									{$i18n.t('Artifact')}
								{:else if type === 'chat'}
									{$i18n.t('Chat')}
								{:else if type === 'folder'}
									{$i18n.t('Folder')}
								{:else}
									{type}
								{/if}
							</div>
						{/if}
					</div>
				</div>
			</Tooltip>
		{/if}
	</button>

	{#if dismissible}
		<div class=" absolute -top-[3px] -end-[3px] flex">
			<button
				aria-label={$i18n.t('Remove File')}
				class=" bg-base-0 text-base-1000 border border-base-50 rounded-full {($settings?.highContrastMode ??
				false)
					? ''
					: 'hover-reveal transition'}"
				type="button"
				on:click|stopPropagation={() => {
					dispatch('dismiss');
				}}
			>
				<XMark className={'size-4'} />
			</button>

			<!-- <button
				class=" p-1 dark:text-base-300 dark:hover:text-base-0 hover:bg-base-1000/5 dark:hover:bg-base-0/5 rounded-full group-hover:visible invisible transition"
				type="button"
				on:click={() => {
				}}
			>
				<GarbageBin />
			</button> -->
		</div>
	{/if}
</div>
