<script lang="ts">
	import { getContext, tick } from 'svelte';
	import LanguageModeSelect from '$lib/components/common/LanguageModeSelect.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import type { I18nEntry } from '$lib/utils/translationDictionary';
	import languages from '$lib/i18n/locales/languages.json';
	import { withListFocus } from '$lib/utils/listFocus';

	const i18n = getContext<any>('i18n');
	export let entries: I18nEntry[] = [];
	let locale =
		languages.find((language) => language.code === $i18n.language)?.code ??
		languages.find((language) => language.code === $i18n.resolvedLanguage)?.code ??
		'en-US';
	let list: HTMLDivElement;
	let addButton: HTMLButtonElement;
	const fieldClass =
		'block min-h-5 max-h-40 min-w-0 w-full resize-none bg-transparent text-[0.8125rem] leading-5 outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700 [field-sizing:content]';
	const add = async () => {
		if (!entries.length || entries.at(-1)?.content.trim()) {
			entries = [...entries, { content: '', i18n: {} }];
		}
		await tick();
		list.lastElementChild?.querySelector('textarea')?.focus();
	};
</script>

<div class="space-y-1.5">
	<div class="flex min-h-7 flex-wrap items-center justify-between gap-x-2 gap-y-1">
		<div class="text-xs text-base-800 dark:text-base-200">
			{$i18n.t('settings.admin.general.translations.uiTranslations.label')}
		</div>
		<div class="ms-auto flex shrink-0 items-center gap-1">
			{#if entries.length}<LanguageModeSelect
					bind:value={locale}
					includeDefault={false}
					className="w-fit"
				/>{/if}
			<Tooltip content={$i18n.t('settings.admin.general.translations.addTranslation.label')}>
				<button
					bind:this={addButton}
					type="button"
					aria-label={$i18n.t('settings.admin.general.translations.addTranslation.label')}
					on:click={add}
					class="flex size-6 items-center justify-end text-base-400 dark:text-base-600"
				>
					<Plus className="size-3.5" />
				</button>
			</Tooltip>
		</div>
	</div>
	<div class="text-[0.6875rem] text-base-500 dark:text-base-400">
		{$i18n.t('settings.admin.general.translations.uiTranslations.description')}
	</div>
	<div bind:this={list} class="flex flex-col gap-1.5">
		{#each entries as entry, index (entry)}
			<div
				class="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_1.5rem] items-center gap-2 rounded-lg border border-base-100/40 px-2 py-1 transition focus-within:border-blue-400 dark:border-base-850/50 dark:focus-within:border-blue-500"
			>
				<textarea
					rows="1"
					bind:value={entry.content}
					aria-label={$i18n.t('Key')}
					placeholder={$i18n.t('Key')}
					class="{fieldClass} text-base-500 dark:text-base-400"
				></textarea>
				<textarea
					rows="1"
					value={entry.i18n[locale]?.content ?? ''}
					aria-label={$i18n.t('Value')}
					placeholder={$i18n.t('Value')}
					class="{fieldClass} text-base-700 dark:text-base-200"
					on:input={(event) => {
						entry.i18n = { ...entry.i18n, [locale]: { content: event.currentTarget.value } };
					}}
				></textarea>
				<Tooltip
					content={`${$i18n.t('Delete')} · ${languages.find((language) => language.code === locale)?.title ?? locale}`}
				>
					<button
						type="button"
						aria-label={`${$i18n.t('Delete')} · ${languages.find((language) => language.code === locale)?.title ?? locale}`}
						data-focus-row={index}
						on:click={() =>
							withListFocus(
								list,
								`${index}`,
								() => {
									delete entry.i18n[locale];
									entries = entries.filter(
										(item) =>
											item !== entry || Object.values(item.i18n).some((text) => text.content.trim())
									);
								},
								addButton
							)}
						class="flex size-6 shrink-0 items-center justify-center text-base-400 hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
					>
						<XMark className="size-3.5" />
					</button>
				</Tooltip>
			</div>
		{/each}
	</div>
</div>
