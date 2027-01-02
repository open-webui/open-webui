<script lang="ts">
	import { getContext } from 'svelte';
	const i18n = getContext('i18n');

	import { autoDir, copyToClipboard } from '$lib/utils';
	import { settings } from '$lib/stores';
	import MarkdownTokens from './MarkdownTokens.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import DocumentDuplicate from '$lib/components/icons/DocumentDuplicate.svelte';

	export let id: string = '';
	export let token: any;
	export let tokenIdx: number = 0;

	export let done: boolean = true;
	export let editCodeBlock: boolean = true;
	export let allowEmbeds: boolean = false;
	export let sourceIds: string[] = [];
	export let onTaskClick: Function = () => {};
	export let onSourceClick: Function = () => {};

	$: fenceType = token.fenceType ?? 'default';
	$: attributes = token.attributes ?? {};

	$: label =
		attributes.subject || fenceType.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
	$: header = attributes.recipient ? `${label} · ${attributes.recipient}` : label;

	let copied = false;

	const copyText = async () => {
		copied = true;
		await copyToClipboard(token.text, null, $settings?.copyFormatted ?? false);
		setTimeout(() => {
			copied = false;
		}, 1000);
	};
</script>

<div class="relative group my-2 rounded-2xl border border-base-100 dark:border-base-800 px-4 py-3">
	<div class="flex items-center justify-between gap-2 mb-2">
		<span
			class="text-xs font-normal text-base-500 dark:text-base-400 truncate"
			dir="auto"
			title={header}
		>
			{header}
		</span>

		<div class="hover-reveal flex gap-0.5 shrink-0">
			<Tooltip content={copied ? $i18n.t('Copied') : $i18n.t('Copy')}>
				<button
					aria-label={copied ? $i18n.t('Copied') : $i18n.t('Copy')}
					class="p-1 rounded-lg bg-transparent hover:bg-base-1000/5 dark:hover:bg-base-0/5 transition"
					on:click={(e) => {
						e.stopPropagation();
						copyText();
					}}
				>
					{#if copied}
						<svg
							xmlns="http://www.w3.org/2000/svg"
							fill="none"
							viewBox="0 0 24 24"
							stroke-width="1.5"
							stroke="currentColor"
							class="size-3.5 text-green-500"
						>
							<path stroke-linecap="round" stroke-linejoin="round" d="m4.5 12.75 6 6 9-13.5" />
						</svg>
					{:else}
						<DocumentDuplicate className="size-3.5" strokeWidth="1.5" />
					{/if}
				</button>
			</Tooltip>
		</div>
	</div>

	<!-- Content -->
	<div class="prose-sm" use:autoDir>
		<MarkdownTokens
			id={`${id}-${tokenIdx}-cf`}
			tokens={token.tokens}
			{done}
			{allowEmbeds}
			{editCodeBlock}
			{sourceIds}
			{onTaskClick}
			{onSourceClick}
		/>
	</div>
</div>
