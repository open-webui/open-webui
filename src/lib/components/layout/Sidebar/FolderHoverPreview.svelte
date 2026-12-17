<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onMount } from 'svelte';
	import { LinkPreview } from 'bits-ui';
	import {
		folderStates,
		folderChatPageKey,
		loadFolderDetails,
		loadFolderChatPage,
		type FolderDetails
	} from '$lib/stores/folderStates';
	import { machines, models } from '$lib/stores';
	import { modelNameFromId } from '$lib/utils/machines';
	import Emoji from '$lib/components/common/Emoji.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import FolderIcon from '$lib/components/icons/Folder.svelte';
	import EditPencil from './icons/EditPencil.svelte';
	import ChatBubble from '$lib/components/icons/ChatBubble.svelte';
	import Document from '$lib/components/icons/Document.svelte';
	import Sparkles from '$lib/components/icons/Sparkles.svelte';
	import Server from '$lib/components/icons/Server.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	const i18n: any = getContext('i18n');

	export let folder;
	export let isWritable = false;
	export let onEdit = () => {};

	let details: FolderDetails | null = null;
	let total: number | null = null;
	let loading = true;
	$: details = $folderStates[folder.id]?.details ?? null;
	$: total = $folderStates[folder.id]?.chatPages[folderChatPageKey()]?.total ?? null;

	$: modelNames = (details?.data?.model_ids ?? []).map(
		(id) => ($models ?? []).find((model) => model.id === id)?.name ?? modelNameFromId(id)
	);
	$: files = details?.data?.files ?? [];
	$: machineName = folder.machine_id
		? ($machines ?? []).find(({ id }) => id === folder.machine_id)?.name || $i18n.t('Machine')
		: '';

	onMount(async () => {
		await Promise.all([
			loadFolderDetails(getAccessToken(), folder.id).catch(() => null),
			loadFolderChatPage(getAccessToken(), folder.id).catch(() => null)
		]);
		loading = false;
	});
</script>

<LinkPreview.Portal>
	<LinkPreview.Content
		class="z-[9999] hidden w-[20rem] max-w-[calc(100vw-1.5rem)] max-h-[calc(100dvh-1.5rem)] overflow-y-auto rounded-2xl bg-base-0 text-[0.8125rem] font-normal text-base-900 shadow-[0_16px_40px_-28px_rgba(0,0,0,0.55)] ring-1 ring-base-1000/5 md:block dark:bg-base-850 dark:text-base-100 dark:ring-base-0/10"
		side={document.documentElement.dir === 'rtl' ? 'left' : 'right'}
		align="start"
		sideOffset={12}
	>
		<div class="space-y-1.5 px-3 py-2">
			<div class="flex items-center gap-2 leading-5">
				<div class="shrink-0 text-base-500 dark:text-base-400">
					{#if folder.meta?.icon}
						<Emoji className="size-3.5" shortCode={folder.meta.icon} />
					{:else}
						<FolderIcon className="size-3.5" />
					{/if}
				</div>
				<div class="min-w-0 break-words">{folder.name}</div>
			</div>
			<div class="flex items-center gap-2 text-xs text-base-500 dark:text-base-400">
				<ChatBubble className="size-3.5 shrink-0" />
				{#if loading && total === null}
					<Spinner className="size-3" />
				{:else if total !== null}
					<span>{total.toLocaleString()} {$i18n.t(total === 1 ? 'Chat' : 'Chats')}</span>
				{:else}
					<span>{$i18n.t('Something went wrong :/')}</span>
				{/if}
				{#if !folder.shared && (folder.unread_count ?? 0) > 0}
					<span>·</span>
					<span
						>{folder.unread_count.toLocaleString()}
						{$i18n.t('Unread or waiting for approval')}</span
					>
				{/if}
			</div>
		</div>

		{#if machineName || modelNames.length || files.length || folder.shared}
			<div class="space-y-1.5 border-t border-base-50/60 px-3 py-2 dark:border-base-800/25">
				{#if folder.shared}
					<div class="text-xs text-base-500 dark:text-base-400">
						{$i18n.t('Shared')}{folder.owner_name ? ` · ${folder.owner_name}` : ''}
					</div>
				{/if}
				{#if machineName}
					<Tooltip
						className="flex items-center gap-2"
						content={[machineName, folder.directory].filter(Boolean).join(' · ')}
						placement="top-start"
						tippyOptions={{ zIndex: 10000 }}
					>
						<Server className="size-3.5 shrink-0 text-base-500 dark:text-base-400" />
						<span class="shrink-0">{machineName}</span>
						{#if folder.directory}
							<span class="min-w-0 truncate font-mono text-xs text-base-500 dark:text-base-400"
								>{folder.directory}</span
							>
						{/if}
					</Tooltip>
				{/if}
				{#if modelNames.length}
					<div class="flex items-start gap-2">
						<Sparkles className="mt-0.5 size-3.5 shrink-0 text-base-500 dark:text-base-400" />
						<div class="min-w-0 break-words" title={$i18n.t('Default Model')}>
							{modelNames.join(', ')}
						</div>
					</div>
				{/if}
				{#if files.length}
					<div class="flex items-center gap-2">
						<Document className="size-3.5 shrink-0 text-base-500 dark:text-base-400" />
						<span>
							{$i18n.t('Knowledge')} · {files.length.toLocaleString()}
							{$i18n.t(files.length === 1 ? 'File' : 'Files')}
						</span>
					</div>
				{/if}
			</div>
		{/if}

		{#if isWritable}
			<div class="border-t border-base-50/60 p-1 dark:border-base-800/25">
				<button
					type="button"
					class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] transition hover:bg-base-50/60 dark:hover:bg-base-800/60"
					on:click={onEdit}
				>
					<EditPencil className="size-3.5 text-base-500 dark:text-base-400" />
					{$i18n.t('Edit Folder')}
				</button>
			</div>
		{/if}
	</LinkPreview.Content>
</LinkPreview.Portal>
