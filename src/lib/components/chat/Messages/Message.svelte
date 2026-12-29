<script lang="ts">
	import { toast } from 'svelte-sonner';

	import { tick, getContext, onMount, createEventDispatcher } from 'svelte';
	const dispatch = createEventDispatcher();
	const i18n = getContext('i18n');

	import { settings } from '$lib/stores';
	import {
		copyToClipboard,
		isInternalMessage,
		messageTimestampDate,
		needsDateSeparator
	} from '$lib/utils';

	import DateSeparator from '$lib/components/common/DateSeparator.svelte';
	import MultiResponseMessages from './MultiResponseMessages.svelte';
	import ResponseMessage from './ResponseMessage.svelte';
	import UserMessage from './UserMessage.svelte';

	export let chatId;
	export let selectedModels = [];
	export let idx = 0;

	export let history;
	export let messageId;

	export let user;

	export let setInputText: Function = () => {};
	export let gotoMessage;
	export let showPreviousMessage;
	export let showNextMessage;
	export let updateChat;

	export let editMessage;
	export let saveMessage;
	export let deleteMessage;
	export let rateMessage;
	export let actionMessage;
	export let submitMessage;

	export let regenerateResponse;
	export let continueResponse;
	export let mergeResponses;

	export let addMessages;
	export let onToolCallResolved: Function = () => {};
	export let forkHandler: Function | null = null;
	export let triggerScroll;
	export let readOnly = false;
	export let writeAccess = false;
	export let allowDelete = true;
	export let allowToolApproval: boolean = false;
	export let compactPreview = false;
	export let editCodeBlock = true;
	export let topPadding = false;
	export let onInsertToNote: ((content: string) => void) | null = null;
	export let onOpenPreview: ((code?: string) => void) | null = null;
	export let onOpenPath: ((path: string, modelId?: string) => void) | null = null;

	// Shown at the top of the reply to it.
	$: shownInReply =
		isInternalMessage(history.messages[messageId]) &&
		history.messages[messageId].childrenIds?.length > 0;

	// Compare against the parent in history, as older messages may not be rendered yet.
	const showsDateSeparator = (history: any, messageId: string) => {
		const message = history.messages[messageId];
		if (!message?.timestamp || isInternalMessage(message)) return false;
		if (!messageTimestampDate(message.timestamp * 1000)) return false;

		const visited = new Set([messageId]);
		let previous = history.messages[message.parentId];
		while (previous && (!previous.timestamp || isInternalMessage(previous))) {
			if (visited.has(previous.id)) return false;
			visited.add(previous.id);
			previous = history.messages[previous.parentId];
		}

		if (!previous) return true;
		return needsDateSeparator(
			message.timestamp * 1000,
			previous.timestamp * 1000,
			(previous.meta?.response_ended_at ?? previous.timestamp) * 1000
		);
	};

	$: dateSeparator = !compactPreview && showsDateSeparator(history, messageId);

	// Keep the latest turn's real height when assigning a chat ID remounts the message list, and once
	// it is no longer the latest: virtualizing it on screen blanks it before it is drawn again.
	let wasCurrentTurn = false;
	$: if (
		messageId === history.currentId ||
		messageId === history.messages[history.currentId]?.parentId
	)
		wasCurrentTurn = true;

	// WebKit's content-visibility implementation has paint bugs that leave
	// on-screen messages blank (#26712), so skip virtualization there
	// iOS WebViews and home screen apps carry no Safari token, hence the vendor check
	const isWebKit =
		navigator.vendor === 'Apple Computer, Inc.' ||
		/^((?!chrome|android).)*safari/i.test(navigator.userAgent);

	// Firefox scroll anchoring ignores content-visibility height changes, so scrolling up jumps
	const isFirefox = /firefox/i.test(navigator.userAgent);
</script>

<div
	role="listitem"
	aria-live={messageId === history.currentId ? 'polite' : undefined}
	class="flex flex-col justify-between px-3.5 mb-3 w-full {($settings?.widescreenMode ?? null)
		? 'max-w-full'
		: 'max-w-[58rem]'} mx-auto rounded-lg group message-listitem"
	class:hidden={shownInReply}
	class:message-virtualized={!isWebKit && !isFirefox && !wasCurrentTurn}
>
	{#if history.messages[messageId]}
		{#if dateSeparator}
			<DateSeparator timestamp={history.messages[messageId].timestamp * 1000} />
		{/if}

		{#if history.messages[messageId].role === 'user'}
			<UserMessage
				{user}
				{chatId}
				{history}
				{messageId}
				isFirstMessage={idx === 0}
				siblings={history.messages[messageId].parentId !== null
					? (history.messages[history.messages[messageId].parentId]?.childrenIds ?? [])
					: (Object.values(history.messages)
							.filter((message) => message.parentId === null)
							.map((message) => message.id) ?? [])}
				{gotoMessage}
				{showPreviousMessage}
				{showNextMessage}
				{editMessage}
				{deleteMessage}
				{allowDelete}
				{readOnly}
				{writeAccess}
				{compactPreview}
				{editCodeBlock}
				{topPadding}
			/>
		{:else if compactPreview || (history.messages[history.messages[messageId].parentId]?.models?.length ?? 1) === 1}
			<ResponseMessage
				{chatId}
				{history}
				{messageId}
				{selectedModels}
				isLastMessage={messageId === history.currentId}
				siblings={history.messages[history.messages[messageId].parentId]?.childrenIds ?? []}
				{setInputText}
				{gotoMessage}
				{showPreviousMessage}
				{showNextMessage}
				{updateChat}
				{editMessage}
				{saveMessage}
				{rateMessage}
				{actionMessage}
				{submitMessage}
				{deleteMessage}
				{allowDelete}
				{allowToolApproval}
				{continueResponse}
				{regenerateResponse}
				{addMessages}
				{onToolCallResolved}
				{forkHandler}
				{readOnly}
				{compactPreview}
				{editCodeBlock}
				{topPadding}
				{onInsertToNote}
				{onOpenPreview}
				{onOpenPath}
				{writeAccess}
			/>
		{:else}
			{#key messageId}
				<MultiResponseMessages
					bind:history
					{chatId}
					{messageId}
					{selectedModels}
					isLastMessage={messageId === history?.currentId}
					{setInputText}
					{updateChat}
					{editMessage}
					{saveMessage}
					{rateMessage}
					{actionMessage}
					{submitMessage}
					{deleteMessage}
					{allowDelete}
					{allowToolApproval}
					{continueResponse}
					{regenerateResponse}
					{mergeResponses}
					{triggerScroll}
					{addMessages}
					{onToolCallResolved}
					{forkHandler}
					{readOnly}
					{compactPreview}
					{editCodeBlock}
					{topPadding}
					{onInsertToNote}
					{onOpenPreview}
					{onOpenPath}
					{writeAccess}
				/>
			{/key}
		{/if}
	{/if}
</div>

<style>
	/* Browser-native virtualization: skip rendering of off-screen messages
	   without destroying their component trees. Replaces the JS-based
	   culling that caused catastrophic mount/destroy thrashing. */
	.message-virtualized {
		content-visibility: auto;
		contain-intrinsic-size: auto 150px;
	}
</style>
