<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { commentSurface, contentHash } from '$lib/components/comments/anchors';
	import { getContext, onDestroy } from 'svelte';
	import Collapsible from '$lib/components/common/Collapsible.svelte';
	import FileItem from '$lib/components/common/FileItem.svelte';
	import Image from '$lib/components/common/Image.svelte';
	import ToolCallDisplay from '$lib/components/common/ToolCallDisplay.svelte';
	import ToolOutputFile from './ToolOutputFile.svelte';
	import VisualizationToolCall from './VisualizationToolCall.svelte';
	import { resolveChatMessageToolCall } from '$lib/apis/chats';
	import { selectedMachineId, settings } from '$lib/stores';
	import { toast } from 'svelte-sonner';

	import Markdown from './Markdown.svelte';
	import ConsecutiveDetailsGroup from './Markdown/ConsecutiveDetailsGroup.svelte';
	import ContextCompactionLabel from './ContextCompactionLabel.svelte';
	import {
		buildOutputDisplayItems,
		foldOutputSteps,
		type OutputDetailToken,
		type OutputDisplayItem,
		type OutputItem
	} from './structuredOutput';

	export let id = '';
	export let chatId = '';
	export let messageId = '';
	export let output: OutputItem[] = [];
	export let items: OutputDisplayItem[] | null = null;
	export let responseStartedAt: number | null = null;
	export let responseEndedAt: number | null = null;
	export let done = true;
	export let model = null;
	export let save = false;
	export let preview = false;
	export let commentToolbarId: string | undefined = undefined;
	export let compactPreview = false;
	export let renderMarkdown = true;
	export let editCodeBlock = true;
	export let topPadding = false;
	export let allowEmbeds = false;
	export let allowToolApproval: boolean = false;
	export let sourceIds: string[] = [];
	export let formatMessageContent: (content: string) => string = (content) => content;
	export let onSave: any = () => {};
	export let onSourceClick: any = () => {};
	export let onOpenPath: ((path: string) => void) | null = null;
	export let onTaskClick: any = () => {};
	export let onUpdate: any = () => {};
	export let onPreview: any = () => {};
	export let onToolCallResolved: any = () => {};

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const getDetailTitle = (detailToken: OutputDetailToken): any => detailToken.summary;
	const getDetailAttributes = (detailToken: OutputDetailToken): any => detailToken.attributes;
	const getDetailContent = (detailToken: OutputDetailToken): string =>
		detailToken.attributes?.type === 'reasoning'
			? detailToken.text
					.split('\n')
					.map((line) => (line.startsWith('>') ? line : `> ${line}`))
					.join('\n')
			: detailToken.text;
	const stepsTitle: any = '';
	let resolvingCallId = '';

	const resolveToolCall = async (callId: string, approved: boolean) => {
		if (!chatId || !messageId || !callId || resolvingCallId) {
			return;
		}

		resolvingCallId = callId;
		try {
			const res = await resolveChatMessageToolCall(
				getAccessToken(),
				chatId,
				messageId,
				callId,
				approved ? 'approve' : 'reject'
			);
			onToolCallResolved(res);
		} catch (err) {
			toast.error(String(err));
		} finally {
			resolvingCallId = '';
		}
	};

	$: detailButtonClassName = `py-0.5 ${
		compactPreview ? 'text-xs' : 'text-[0.90625rem]'
	} text-base-400 dark:text-base-500 hover:text-base-500 dark:hover:text-base-400 transition`;

	$: displayItems =
		items ??
		($settings?.collapseIntermediateSteps
			? foldOutputSteps(buildOutputDisplayItems(output))
			: buildOutputDisplayItems(output));

	// Ticks the "Working for" row while a folded reply streams.
	let now = Date.now() / 1000;
	let clock: ReturnType<typeof setInterval> | undefined;
	$: if (!done && displayItems[0]?.type === 'steps') {
		clock ??= setInterval(() => (now = Date.now() / 1000), 1000);
	} else if (clock) {
		clearInterval(clock);
		clock = undefined;
	}
	onDestroy(() => clearInterval(clock));

	$: stepsAttributes = {
		type: 'steps',
		done: done ? 'true' : 'false',
		duration:
			responseStartedAt === null
				? null
				: done
					? responseEndedAt === null
						? null
						: responseEndedAt - responseStartedAt
					: Math.max(0, now - responseStartedAt)
	} as any;
</script>

{#each displayItems as displayItem (displayItem.id)}
	{#if displayItem.type === 'message'}
		{#if renderMarkdown}
			<div
				class="markdown-prose"
				use:commentSurface={{
					resource_type: 'chat',
					resource_id: chatId,
					target_type: 'chat_message',
					target_id: messageId,
					surface_id: displayItem.id,
					content_hash: () => contentHash(displayItem.text),
					enabled: done && !compactPreview && !!chatId,
					toolbar_id: commentToolbarId
				}}
			>
				<Markdown
					id={`${id}-${displayItem.id}`}
					{chatId}
					{messageId}
					content={formatMessageContent(displayItem.text)}
					{onOpenPath}
					{model}
					{save}
					{preview}
					{compactPreview}
					{done}
					{allowEmbeds}
					{editCodeBlock}
					{topPadding}
					{sourceIds}
					{onSourceClick}
					{onTaskClick}
					{onToolCallResolved}
					{onSave}
					{onUpdate}
					{onPreview}
				/>
			</div>
		{:else}
			<div
				class="whitespace-pre-wrap text-[0.90625rem]"
				use:commentSurface={{
					resource_type: 'chat',
					resource_id: chatId,
					target_type: 'chat_message',
					target_id: messageId,
					surface_id: displayItem.id,
					content_hash: () => contentHash(displayItem.text),
					enabled: done && !compactPreview && !!chatId,
					toolbar_id: commentToolbarId
				}}
			>
				{displayItem.text}
			</div>
		{/if}
	{:else if displayItem.type === 'visualization'}
		<VisualizationToolCall
			call={displayItem.call}
			result={displayItem.result}
			{chatId}
			{messageId}
			messageDone={done}
			{allowEmbeds}
			{compactPreview}
			resolvable={!!chatId && !!messageId && (save || allowToolApproval)}
			resolving={resolvingCallId === (displayItem.call.call_id ?? displayItem.call.id)}
			onResolve={(approved) =>
				resolveToolCall(displayItem.call.call_id ?? displayItem.call.id ?? '', approved)}
		/>
	{:else if displayItem.type === 'image'}
		<Image src={displayItem.src} alt={$i18n.t('Generated Image')} />
	{:else if displayItem.type === 'detail_group'}
		<ConsecutiveDetailsGroup
			id={`${id}-${displayItem.id}`}
			tokens={displayItem.tokens}
			messageDone={done}
			{compactPreview}
			{allowEmbeds}
			resolvable={!!chatId && !!messageId && (save || allowToolApproval)}
			{resolvingCallId}
			onResolve={resolveToolCall}
		>
			<div slot="content">
				{#each displayItem.tokens as detailToken, detailIndex}
					{#if detailToken.attributes?.type === 'tool_calls'}
						<ToolCallDisplay
							id={`${id}-${displayItem.id}-${detailIndex}-tool-call`}
							attributes={detailToken.attributes}
							view={detailToken.view ?? null}
							resultContent={detailToken.text}
							grouped={true}
							resolvable={!!chatId && !!messageId && (save || allowToolApproval)}
							resolving={resolvingCallId === detailToken.attributes?.id}
							onResolve={(approved) => resolveToolCall(detailToken.attributes?.id ?? '', approved)}
							open={$settings?.expandDetails ?? false}
							className="w-full"
							buttonClassName={detailButtonClassName}
						/>
					{:else if detailToken.text?.length > 0}
						<Collapsible
							title={getDetailTitle(detailToken)}
							open={$settings?.expandDetails ?? false}
							attributes={getDetailAttributes(detailToken)}
							messageDone={done}
							className="w-full"
							buttonClassName={detailButtonClassName}
						>
							<div class="mb-1.5" slot="content">
								<div class="markdown-prose">
									<Markdown
										id={`${id}-${displayItem.id}-${detailIndex}-detail`}
										{chatId}
										{messageId}
										content={getDetailContent(detailToken)}
										done={done || detailToken.attributes?.done === 'true'}
										{allowEmbeds}
										{save}
										{preview}
										{compactPreview}
										{editCodeBlock}
										{onToolCallResolved}
									/>
								</div>
							</div>
						</Collapsible>
					{:else}
						<Collapsible
							title={getDetailTitle(detailToken)}
							open={false}
							disabled={true}
							attributes={getDetailAttributes(detailToken)}
							messageDone={done}
							className="w-full"
							buttonClassName={detailButtonClassName}
						/>
					{/if}
				{/each}
			</div>
		</ConsecutiveDetailsGroup>
	{:else if displayItem.type === 'file'}
		{#if displayItem.item?.displayed || ($settings?.machineFileDisplay ?? $settings?.terminalFileDisplay) === 'inline'}
			<ToolOutputFile item={displayItem.item} {chatId} modelId={model?.id ?? null} {allowEmbeds} />
		{:else}
			{@const path = String(displayItem.item.full_path || displayItem.item.path)}
			<!-- The file can only be opened while its machine is selected. -->
			<div
				class="my-1.5 max-w-full inert:opacity-50"
				inert={displayItem.item.machine_selector !== $selectedMachineId}
			>
				<FileItem
					item={{ type: 'filesystem', path }}
					name={String(displayItem.item.name || path.split('/').at(-1))}
					type="filesystem"
					size={0}
					small={true}
				/>
			</div>
		{/if}
	{:else if displayItem.type === 'resource'}
		<div class="my-1.5 max-w-full">
			<FileItem
				item={displayItem.item}
				name={displayItem.item.name}
				type={displayItem.item.type}
				size={0}
				small={true}
			/>
		</div>
	{:else if displayItem.type === 'steps'}
		<Collapsible
			title={stepsTitle}
			attributes={stepsAttributes}
			open={!done}
			messageDone={done}
			className="w-full"
			buttonClassName={detailButtonClassName}
		>
			<div slot="content">
				<svelte:self
					id={`${id}-${displayItem.id}`}
					{chatId}
					{messageId}
					items={displayItem.items}
					{done}
					{model}
					{save}
					{preview}
					{commentToolbarId}
					{compactPreview}
					{renderMarkdown}
					{editCodeBlock}
					{topPadding}
					{allowEmbeds}
					{allowToolApproval}
					{sourceIds}
					{formatMessageContent}
					{onOpenPath}
					{onSave}
					{onSourceClick}
					{onTaskClick}
					{onUpdate}
					{onPreview}
					{onToolCallResolved}
				/>
			</div>
		</Collapsible>
	{:else if displayItem.type === 'context_compaction'}
		<!-- A finished reply can't still be compacting; its run was stopped first. -->
		{#if displayItem.status !== 'in_progress' || !done}
			<ContextCompactionLabel
				summary={displayItem.summary}
				status={displayItem.status}
				{compactPreview}
			/>
		{/if}
	{:else}
		{@const detailToken = displayItem.token}
		{#if detailToken.attributes?.type === 'tool_calls'}
			<ToolCallDisplay
				id={`${id}-${displayItem.id}-tool-call`}
				attributes={detailToken.attributes}
				view={detailToken.view ?? null}
				resultContent={detailToken.text}
				{allowEmbeds}
				resolvable={!!chatId && !!messageId && (save || allowToolApproval)}
				resolving={resolvingCallId === detailToken.attributes?.id}
				onResolve={(approved) => resolveToolCall(detailToken.attributes?.id ?? '', approved)}
				open={$settings?.expandDetails ?? false}
				className="w-full space-y-2"
				buttonClassName={detailButtonClassName}
			/>
		{:else if detailToken.text?.length > 0}
			<Collapsible
				title={getDetailTitle(detailToken)}
				open={$settings?.expandDetails ?? false}
				attributes={getDetailAttributes(detailToken)}
				messageDone={done}
				className="w-full space-y-2"
				buttonClassName={detailButtonClassName}
			>
				<div class="mb-1.5" slot="content">
					<div class="markdown-prose">
						<Markdown
							id={`${id}-${displayItem.id}-detail`}
							{chatId}
							{messageId}
							content={getDetailContent(detailToken)}
							done={done || detailToken.attributes?.done === 'true'}
							{allowEmbeds}
							{save}
							{preview}
							{compactPreview}
							{editCodeBlock}
							{onToolCallResolved}
						/>
					</div>
				</div>
			</Collapsible>
		{:else}
			<Collapsible
				title={getDetailTitle(detailToken)}
				open={false}
				disabled={true}
				attributes={getDetailAttributes(detailToken)}
				messageDone={done}
				className="w-full space-y-2"
				buttonClassName={detailButtonClassName}
			/>
		{/if}
	{/if}
{/each}
