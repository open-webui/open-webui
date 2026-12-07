<script lang="ts">
	import DOMPurify from 'dompurify';
	import dayjs from 'dayjs';
	import { marked } from 'marked';
	import { getContext, createEventDispatcher } from 'svelte';

	const dispatch = createEventDispatcher();
	const i18n = getContext('i18n');

	import { WEBUI_NAME } from '$lib/stores';
	import { WEBUI_VERSION } from '$lib/constants';
	import Modal from '../common/Modal.svelte';
	import ArrowUpCircle from '../icons/ArrowUpCircle.svelte';
	import XMark from '../icons/XMark.svelte';

	export let version: { current: string; latest: string; released_at?: string; notes?: string } = {
		current: WEBUI_VERSION,
		latest: WEBUI_VERSION
	};

	let showNotes = false;

	const releaseUrl = `https://github.com/open-webui/open-webui/releases/tag/v${version.latest}`;

	// Splits the release notes into the sections ChangelogModal shows ("### Added" and its bullets). Each entry is
	// an <li> of inline HTML, the same markup the backend gives ChangelogModal, so the prose styles space it alike.
	const toSections = (notes: string) => {
		const sections: { title: string; entries: string[] }[] = [];
		for (const token of marked.lexer(notes)) {
			if (token.type === 'heading') {
				sections.push({ title: token.text.toLowerCase(), entries: [] });
			} else if (token.type === 'list' && sections.length > 0) {
				sections[sections.length - 1].entries.push(
					...token.items.map(
						(item: { text: string }) => `<li>${marked.parseInline(item.text) as string}</li>`
					)
				);
			}
		}
		return sections.filter((section) => section.entries.length > 0);
	};

	$: sections = version.notes ? toSections(version.notes) : [];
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

		{#if sections.length > 0}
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
		class="-me-0.5 flex size-5 shrink-0 items-center justify-center rounded-md text-base-400 transition hover:bg-base-100 hover:text-base-700 dark:text-base-500 dark:hover:bg-base-800 dark:hover:text-base-200"
		on:click={() => {
			dispatch('close');
		}}
	>
		<XMark className="size-3.5" />
	</button>
</div>

<!-- The same layout as ChangelogModal, for the release the instance hasn't installed yet. -->
{#if sections.length > 0}
	<Modal
		ariaLabel={`${$i18n.t("What's New in")} ${$WEBUI_NAME}`}
		bind:show={showNotes}
		size="xl"
		className="bg-base-0 dark:bg-base-900 rounded-3xl overflow-hidden"
		containerClassName="p-3"
	>
		<div class="flex max-h-[80vh] flex-col">
			<div
				class="flex shrink-0 items-start justify-between gap-4 px-4 pb-2.5 pt-3 dark:text-base-0 text-base-1000"
			>
				<div class="min-w-0">
					<!-- LICENSE covers this Open WebUI release identifier.
					Do not alter, remove, obscure, or replace it except as LICENSE permits:
					https://docs.openwebui.com/license. -->
					<h2 class="text-sm font-medium m-0 truncate">
						{$i18n.t("What's New in")}
						{$WEBUI_NAME}
					</h2>
					<div class="mt-1 flex items-center gap-2 text-xs text-base-500 dark:text-base-400">
						<span>{$i18n.t('Release Notes')}</span>
						<span class="h-1 w-1 rounded-full bg-base-300 dark:bg-base-700"></span>
						<span>v{version.latest}</span>
					</div>
				</div>

				<button
					class="flex h-8 shrink-0 items-center justify-center rounded-xl text-base-400 transition hover:text-base-700 dark:text-base-500 dark:hover:text-base-200 px-0"
					on:click={() => (showNotes = false)}
					aria-label={$i18n.t('Close')}
				>
					<XMark className={'size-4'} />
				</button>
			</div>

			<div
				class="min-h-0 flex-1 overflow-y-auto px-4 py-2 text-base-700 scrollbar-hidden dark:text-base-100"
			>
				<section class="pe-1">
					<div class="mb-2">
						<h3 class="m-0 text-sm font-normal text-base-950 dark:text-base-0">
							v{version.latest}
						</h3>
						{#if version.released_at}
							<div class="mt-0.5 text-[0.6875rem] text-base-400 dark:text-base-500">
								{dayjs(version.released_at).format('MMM D, YYYY')}
							</div>
						{/if}
					</div>

					{#each sections as section}
						<div class="mb-3 w-full">
							<div
								class="mb-2 text-[0.6875rem] font-normal uppercase tracking-wide {section.title ===
								'added'
									? 'text-blue-600 dark:text-blue-300'
									: section.title === 'fixed'
										? 'text-green-600 dark:text-green-300'
										: section.title === 'changed'
											? 'text-yellow-700 dark:text-yellow-300'
											: section.title === 'removed'
												? 'text-red-600 dark:text-red-300'
												: 'text-base-500 dark:text-base-400'}"
							>
								{section.title}
							</div>

							<div class="space-y-2 text-[0.8125rem] leading-relaxed" role="list">
								{#each section.entries as entry}
									<div class="flex gap-2.5" role="none">
										<span
											class="mt-[0.6em] h-1 w-1 shrink-0 rounded-full bg-base-300 dark:bg-base-700"
											aria-hidden="true"
										></span>
										<!-- The notes come from the update feed, so each entry is sanitized before rendering. -->
										<div
											role="none"
											class="min-w-0 markdown-prose-sm list-none !max-w-none !text-[0.8125rem] text-base-600 dark:text-base-300 [&_*]:!my-0 [&_b]:!font-normal [&_strong]:!font-normal"
										>
											<!-- eslint-disable-next-line svelte/no-at-html-tags -->
											{@html DOMPurify.sanitize(entry)}
										</div>
									</div>
								{/each}
							</div>
						</div>
					{/each}
				</section>
			</div>

			<div class="flex shrink-0 justify-end px-4 pb-3.5 pt-1.5 text-xs">
				<button
					on:click={() => (showNotes = false)}
					class="font-normal text-base-600 transition hover:text-base-950 dark:text-base-400 dark:hover:text-base-0"
				>
					<span class="relative">{$i18n.t("Okay, Let's Go!")}</span>
				</button>
			</div>
		</div>
	</Modal>
{/if}
