<script lang="ts">
	import { getContext } from 'svelte';
	import { copyToClipboard } from '$lib/utils';

	const i18n = getContext<any>('i18n');

	export let contextUsage: any = null;
	export let queuedCount = 0;
	export let todoCount = 0;
	export let chatId = '';
	export let onCompact: (() => void) | undefined = undefined;
	export let showContextDetails = true;

	let copied = false;

	const formatTokenCount = (value: number) => {
		if (value >= 1_000_000) return `${trimNumber(value / 1_000_000)}m`;
		if (value >= 1_000) return `${trimNumber(value / 1_000)}k`;
		return String(value ?? 0);
	};

	const trimNumber = (value: number) =>
		value >= 10 ? String(Math.round(value)) : value.toFixed(1).replace(/\.0$/, '');

	const copyChatId = async () => {
		if (!chatId) return;
		if (!(await copyToClipboard(chatId))) return;
		copied = true;
		setTimeout(() => {
			copied = false;
		}, 1600);
	};

	$: hasThreshold = Number(contextUsage?.threshold) > 0;
	$: percent = hasThreshold ? Math.max(0, Math.round(contextUsage?.percent ?? 0)) : 0;
	$: tokens = formatTokenCount(contextUsage?.estimated_tokens || contextUsage?.tokens || 0);
	$: contextValue = contextUsage
		? hasThreshold
			? `${tokens}/${formatTokenCount(contextUsage.threshold)}`
			: `${tokens} ${$i18n.t('tokens')}`
		: $i18n.t('unknown');
	$: segments = contextUsage?.breakdown
		? [
				{
					tokens: contextUsage.breakdown.system,
					label: $i18n.t('System prompt'),
					color: 'bg-amber-400/80'
				},
				{
					tokens: contextUsage.breakdown.tools,
					label: $i18n.t('Tools'),
					color: 'bg-orange-400/80'
				},
				{
					tokens: contextUsage.breakdown.summary,
					label: $i18n.t('Summary'),
					color: 'bg-teal-400/80'
				},
				{
					tokens: contextUsage.breakdown.conversation,
					label: $i18n.t('Conversation'),
					color: 'bg-blue-400/80'
				}
			].filter((segment) => segment.tokens > 0)
		: [];
	$: segmentTotal = segments.reduce((sum, segment) => sum + segment.tokens, 0);
	// Without a threshold the parts fill the track; with one, the bar is as long as the percent used.
	$: fillWidth = hasThreshold ? Math.min(percent, 100) : 100;
</script>

<div class="space-y-0.5 text-xs">
	<div class="rounded-xl py-0.5 text-base-600 dark:text-base-400">
		<div class="flex min-h-4 items-baseline gap-1.5">
			<span class="min-w-0 flex-1 truncate">
				{$i18n.t('Context')}
				{#if hasThreshold}
					<span class="text-base-500">{$i18n.t('{{percent}}% used', { percent })}</span>
				{/if}
			</span>
			<span class="shrink-0 text-base-500">
				{contextValue}
			</span>
		</div>
		{#if segments.length}
			<div class="mt-1.5 h-1 overflow-hidden rounded-full bg-base-100 dark:bg-base-0/8">
				<div class="flex h-full gap-px" style={`width: ${fillWidth}%`}>
					{#each segments as segment}
						<div
							class="h-full min-w-0.5 rounded-full {segment.color}"
							style={`flex: ${segment.tokens / segmentTotal}`}
						></div>
					{/each}
				</div>
			</div>

			{#if showContextDetails}
				<div class="mt-1.5">
					{#each segments as segment}
						<div class="flex min-h-5 items-center gap-2">
							<span class="size-2 shrink-0 rounded-[2px] {segment.color}"></span>
							<span class="min-w-0 flex-1 truncate">{segment.label}</span>
							<span class="font-mono text-[0.625rem] text-base-400 dark:text-base-600">
								{formatTokenCount(segment.tokens)}
							</span>
						</div>
					{/each}
				</div>
			{/if}
		{:else if hasThreshold}
			<div class="mt-1.5 h-0.5 overflow-hidden rounded-full bg-base-100 dark:bg-base-0/8">
				<div
					class="h-full rounded-full bg-base-300 dark:bg-base-0/20"
					style={`width: ${Math.min(percent, 100)}%`}
				></div>
			</div>
		{/if}
	</div>

	{#if showContextDetails && (hasThreshold || onCompact)}
		<div class="-mt-1 mb-1 flex min-h-5 items-center gap-3">
			<span class="min-w-0 flex-1 truncate text-base-500">
				{#if hasThreshold}
					{$i18n.t('Compact at {{threshold}}', {
						threshold: formatTokenCount(contextUsage.threshold)
					})}
					{#if contextUsage.context_window}
						<span class="text-base-400 dark:text-base-600">
							/ {formatTokenCount(contextUsage.context_window)}
						</span>
					{/if}
				{/if}
			</span>
			{#if onCompact}
				<button
					type="button"
					class="shrink-0 text-[0.625rem] text-base-400 transition-colors duration-75 hover:text-base-500 dark:text-base-600 dark:hover:text-base-500"
					on:click={onCompact}
				>
					{$i18n.t('Compact')}
				</button>
			{/if}
		</div>
	{/if}

	{#if queuedCount}
		<div class="flex min-h-5 items-center gap-3 text-base-600 dark:text-base-400">
			<span class="min-w-0 flex-1 truncate">{$i18n.t('Queued messages')}</span>
			<span class="font-mono text-[0.625rem] text-base-400 dark:text-base-600">
				{queuedCount}
			</span>
		</div>
	{/if}

	<div class="flex min-h-5 items-center gap-3 text-base-600 dark:text-base-400">
		<span class="flex-1 whitespace-nowrap">{$i18n.t('Chat ID')}</span>
		{#if chatId}
			<button
				type="button"
				class="min-w-0 max-w-[18rem] truncate font-mono text-[0.625rem] text-base-500 underline-offset-2 transition-colors duration-75 hover:text-base-700 hover:underline dark:hover:text-base-200"
				on:click={copyChatId}
			>
				{copied ? $i18n.t('Copied') : chatId}
			</button>
		{:else}
			<span class="font-mono text-[0.625rem] text-base-400 dark:text-base-600"> none </span>
		{/if}
	</div>

	{#if todoCount}
		<div class="flex min-h-5 items-center gap-3 text-base-600 dark:text-base-400">
			<span class="min-w-0 flex-1 truncate">{$i18n.t('To-dos')}</span>
			<span class="font-mono text-[0.625rem] text-base-400 dark:text-base-600">
				{todoCount}
			</span>
		</div>
	{/if}
</div>
