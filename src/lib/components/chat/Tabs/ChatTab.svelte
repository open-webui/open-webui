<script lang="ts">
	import { getContext } from 'svelte';
	import { get, writable, type Writable } from 'svelte/store';
	import { v4 as uuidv4 } from 'uuid';
	import { user } from '$lib/stores';
	import { convertMessagesToHistory, isRasterImageContentType } from '$lib/utils';
	import Chat from '../Chat.svelte';
	import type { OpenMachinePath } from '../Messages/machinePaths';
	let chatView: Chat | undefined;
	export const startRename = () => chatView?.startRename();
	export const getOverview = () => chatView?.getOverview();
	export const getCurrentChatId = () => chatView?.getCurrentChatId() ?? chatId;
	export let tabTitleEditor: import('svelte').Snippet | undefined = undefined;
	export let tabActions: import('svelte').Snippet | undefined = undefined;
	export let tabBarActions: import('svelte').Snippet | undefined = undefined;

	export let initialPrompt = '';
	export let initialDraft = '';
	export let initialView: any = null;
	export const captureView = () => ({
		draft,
		taskId: chatId ? null : embeddedDraft.taskId,
		files,
		context,
		besideDismissed,
		temporary: chatView?.isTemporary() ?? embeddedDraft.temporary,
		machineId: get(selectedMachineId)
	});
	export let chatId = '';
	export let tabActive = true;
	export let streaming = false;
	export let selectedModelId: string | null = null;
	export let previews: Writable<{ type: string; content: string }[]> = writable([]);
	export let selectedMachineId: Writable<string | null> = writable(null);
	export let onOpenPreview: (code?: string) => void = () => {};
	export let onOpenMachinePath: OpenMachinePath;
	export let onChatUpdate: (chat: {
		id: string;
		title?: string;
	}) => void | Promise<void> = () => {};
	export let parentChatId = '';
	export let besideItem: Record<string, any> | null = null;
	export let onSaveBeside: (() => Promise<void>) | null = null;
	let besideDismissed = !!initialView?.besideDismissed;
	export let parentFolderId: string | null = null;
	export let history;
	export let modelId: string | null = null;
	export let systemPrompt = '';
	const i18n = getContext<any>('i18n');
	const draftKey = uuidv4();
	const restored = !!initialView;
	let draft = initialView?.draft ?? (initialPrompt || initialDraft);
	let files: any[] = initialView?.files ?? [];
	$: chatAllowed =
		$user?.role === 'admin' ||
		($user?.role === 'user' &&
			(chatId || !parentChatId || ($user.permissions?.chat?.side_chat ?? false)));
	// Snapshot the active branch once; later parent edits and streaming stay in the parent.
	let context = (() => {
		if (initialView?.context) return initialView.context;
		if (chatId || !parentChatId) return [];
		const branch: any[] = [];
		let current = history?.currentId;
		const seen = new Set<string>();
		while (current && !seen.has(current) && history.messages[current]) {
			seen.add(current);
			const message = history.messages[current];
			branch.unshift(message);
			current = message.parentId;
		}
		while (branch.at(-1)?.role === 'assistant' && !branch.at(-1)?.done) branch.pop();
		return structuredClone(
			branch.map(
				(
					{ id, role, content, output, files, contextSummary, model, models, timestamp },
					index
				) => ({
					id,
					role,
					content: content ?? '',
					...(output?.length && role === 'assistant' ? { output } : {}),
					files,
					contextSummary,
					model,
					models,
					timestamp,
					done: true,
					parentId: branch[index - 1]?.id ?? null,
					childrenIds: branch[index + 1] ? [branch[index + 1].id] : []
				})
			)
		);
	})();
	const contextFiles = () =>
		context
			.flatMap((message: any) => message.files ?? [])
			.filter(
				(item: any) =>
					['doc', 'text', 'note', 'canvas', 'artifact', 'chat', 'folder', 'collection'].includes(
						item.type
					) ||
					(item.type === 'file' && !isRasterImageContentType(item?.content_type))
			);
	const embeddedDraft = initialView?.embeddedDraft ?? {
		selectedModels: [modelId ?? ''],
		params: context.length
			? {
					system: [
						systemPrompt,
						'This is a separate side conversation. Earlier messages are reference context only. Answer the side question; do not continue the parent task.'
					]
						.filter(Boolean)
						.join('\n\n')
				}
			: {},
		history: convertMessagesToHistory(context),
		chatFiles: contextFiles(),
		temporary: initialView?.temporary,
		taskId: initialView?.taskId,
		...(initialView && 'machineId' in initialView ? { machineId: initialView.machineId } : {}),
		prompt: draft,
		files
	};
	let title = '';
	// Sending clears the input before the chat is created.
	$: if (draft || files.length) title = draft.trim().slice(0, 100);
</script>

{#if chatAllowed}
	<Chat
		bind:this={chatView}
		bind:tabTitleEditor
		bind:tabActions
		bind:tabBarActions
		embedded={true}
		tabbed={true}
		{tabActive}
		{parentChatId}
		{besideItem}
		{onSaveBeside}
		bind:besideDismissed
		chatIdProp={chatId}
		embeddedDraftKey={chatId ? '' : draftKey}
		embeddedDraft={restored || !chatId ? embeddedDraft : null}
		initialPrompt={restored ? '' : initialPrompt}
		bind:prompt={draft}
		bind:streaming
		bind:selectedModelId
		bind:files
		{previews}
		{selectedMachineId}
		{onOpenPreview}
		{onOpenMachinePath}
		draftTitle={title}
		draftFolderId={parentFolderId}
		onSelectEmbeddedChat={(id) => onChatUpdate({ id, title: title || $i18n.t('New Chat') })}
		onEmbeddedChatTitle={(id, chatTitle) => onChatUpdate({ id, title: chatTitle })}
	/>
{:else}
	<p role="status" class="px-4 py-2 text-xs text-base-500">
		{$i18n.t('You do not have permission to use side chat.')}
	</p>
{/if}
