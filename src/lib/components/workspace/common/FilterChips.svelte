<script lang="ts">
	import { getContext, tick } from 'svelte';

	import { clearSections, type FilterSection } from './FilterMenu.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	// The filters set in a FilterMenu, as removable chips, as in Notes.
	export let sections: FilterSection[] = [];
	export let onOpen: () => void = () => {};
	export let onClear: () => void = () => {};

	$: chips = sections
		.filter((section) => section.value.length)
		.map((section) => {
			const values = Array.isArray(section.value) ? section.value : [section.value];
			const picked = values.map(
				(value) =>
					section.items.find((item) => item.value === value) ?? { value, label: value || '' }
			);
			return {
				section,
				value:
					picked.length > 2
						? $i18n.t('{{count}} selected', { count: picked.length })
						: picked.map((item) => item.label).join(', '),
				dots: picked
					.slice(0, 3)
					.map((item) => item.dot)
					.filter(Boolean)
			};
		});
</script>

{#if chips.length}
	<div class="flex flex-wrap items-center gap-1 px-1 pb-1.5">
		{#each chips as chip (chip.section.label)}
			<div
				class="inline-flex h-6 max-w-full items-center overflow-hidden rounded-full border border-base-100 bg-base-50/60 text-xs dark:border-base-850 dark:bg-base-850/50"
			>
				<span class="flex h-full items-center ps-2 pe-1.5 text-base-500 dark:text-base-400"
					>{chip.section.label}</span
				>
				<span class="flex h-full items-center px-1 text-base-400 dark:text-base-500"
					>{$i18n.t('is')}</span
				>
				<button
					type="button"
					class="flex h-full min-w-0 items-center px-1.5 text-base-700 transition-colors hover:bg-base-100 dark:text-base-200 dark:hover:bg-base-800"
					on:click={onOpen}
				>
					{#each chip.dots as dot}<span class="me-1.5 size-1.5 shrink-0 rounded-full {dot}"
						></span>{/each}
					<span class="truncate">{chip.value}</span>
				</button>
				<button
					type="button"
					class="flex h-full w-6 shrink-0 items-center justify-center border-s border-base-100 text-base-400 transition-colors hover:bg-base-100 hover:text-base-700 dark:border-base-850 dark:hover:bg-base-800 dark:hover:text-base-200"
					aria-label={$i18n.t('Remove filter')}
					on:click={() => {
						chip.section.onChange(Array.isArray(chip.section.value) ? [] : '');
						tick().then(onClear);
					}}><XMark className="size-3" /></button
				>
			</div>
		{/each}
		<button
			type="button"
			class="flex size-5 items-center justify-center rounded-full text-base-400 transition-colors hover:text-base-600 dark:text-base-500 dark:hover:text-base-300"
			aria-label={$i18n.t('Clear filters')}
			title={$i18n.t('Clear filters')}
			on:click={() => {
				clearSections(sections);
				tick().then(onClear);
			}}><XMark className="size-3" /></button
		>
	</div>
{/if}
