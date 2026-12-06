<script lang="ts">
	import DOMPurify from 'dompurify';
	import { marked } from 'marked';
	import { getContext, createEventDispatcher } from 'svelte';

	const dispatch = createEventDispatcher();
	const i18n = getContext('i18n');

	import { WEBUI_VERSION } from '$lib/constants';
	import Modal from '../common/Modal.svelte';
	import ArrowUpCircle from '../icons/ArrowUpCircle.svelte';
	import XMark from '../icons/XMark.svelte';

	export let version: { current: string; latest: string; notes?: string } = {
		current: WEBUI_VERSION,
		latest: WEBUI_VERSION
	};

	let showNotes = false;

	const releaseUrl = `https://github.com/open-webui/open-webui/releases/tag/v${version.latest}`;
</script>

<!-- Matches the app's toasts (common/Toaster.svelte). -->
<div
	class="flex w-80 max-w-full items-start gap-2.5 rounded-2xl border border-base-100 bg-base-0 p-3 font-primary text-[0.8125rem] text-base-800 shadow-lg shadow-black/5 dark:border-base-800 dark:bg-base-850 dark:text-base-100 dark:shadow-black/30"
>
	<span class="flex h-[1lh] shrink-0 items-center">
		<ArrowUpCircle className="size-4 text-blue-500" strokeWidth="2" />
	</span>

	<div class="flex min-w-0 flex-1 flex-col gap-0.5">
		<div class="font-medium text-base-900 dark:text-base-50">
			{$i18n.t(`A new version (v{{LATEST_VERSION}}) is now available.`, {
				LATEST_VERSION: version.latest
			})}
		</div>
		<a
			class="text-xs text-base-500 transition hover:text-base-800 dark:text-base-400 dark:hover:text-base-100"
			href={releaseUrl}
			target="_blank"
			rel="noopener noreferrer"
		>
			{$i18n.t('Update for the latest features and improvements.')}
		</a>

		{#if version.notes}
			<div class="mt-2">
				<button
					class="h-6 rounded-lg bg-base-100 px-2 text-xs font-medium text-base-800 transition hover:bg-base-200 dark:bg-base-800 dark:text-base-100 dark:hover:bg-base-700"
					type="button"
					on:click={() => (showNotes = true)}
				>
					{$i18n.t('settings.admin.general.seeWhatSNew.label')}
				</button>
			</div>
		{/if}
	</div>

	<button
		aria-label={$i18n.t('Close')}
		class="-mr-0.5 flex size-5 shrink-0 items-center justify-center rounded-md text-base-400 transition hover:bg-base-100 hover:text-base-700 dark:text-base-500 dark:hover:bg-base-800 dark:hover:text-base-200"
		on:click={() => {
			dispatch('close');
		}}
	>
		<XMark className="size-3.5" />
	</button>
</div>

{#if version.notes}
	<Modal
		ariaLabel={`${$i18n.t("What's New in")} v${version.latest}`}
		bind:show={showNotes}
		size="xl"
		className="bg-base-0 dark:bg-base-900 rounded-3xl overflow-hidden"
		containerClassName="p-3"
	>
		<div class="flex max-h-[80vh] flex-col">
			<div
				class="flex shrink-0 items-start justify-between gap-4 px-4 pb-2.5 pt-3 text-base-1000 dark:text-base-0"
			>
				<div class="min-w-0">
					<h2 class="m-0 truncate text-sm font-medium">
						{$i18n.t("What's New in")} v{version.latest}
					</h2>
					<a
						class="mt-1 block text-xs text-base-500 transition hover:text-base-800 dark:text-base-400 dark:hover:text-base-100"
						href={releaseUrl}
						target="_blank"
						rel="noopener noreferrer">{$i18n.t('Release Notes')}</a
					>
				</div>

				<button
					class="flex h-8 shrink-0 items-center justify-center rounded-xl px-0 text-base-400 transition hover:text-base-700 dark:text-base-500 dark:hover:text-base-200"
					on:click={() => (showNotes = false)}
					aria-label={$i18n.t('Close')}
				>
					<XMark className="size-4" />
				</button>
			</div>

			<!-- The notes come from the update feed, so they are sanitized before rendering. -->
			<div
				class="markdown-prose-sm min-h-0 max-w-none! flex-1 overflow-y-auto px-4 pb-4 text-[0.8125rem]! text-base-700 scrollbar-hidden dark:text-base-100"
			>
				<!-- eslint-disable-next-line svelte/no-at-html-tags -->
				{@html DOMPurify.sanitize(marked.parse(version.notes) as string)}
			</div>
		</div>
	</Modal>
{/if}
