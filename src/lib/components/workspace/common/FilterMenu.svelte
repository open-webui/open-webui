<script lang="ts">
	import { getContext } from 'svelte';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	type Section = {
		label: string;
		value: string;
		items: { value: string; label: string }[];
		onChange: (value: string) => void;
	};

	// $i18n.t('Select view')
	// Each section is a submenu of radio items that starts with "All" (value '').
	export let sections: Section[] = [];

	$: active = sections.some((section) => section.value);
</script>

<!-- Same circle trigger and menu as the filter in Automations and the folder page. -->
<Dropdown align="end">
	<button
		type="button"
		class="relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0 {active
			? 'text-base-800 dark:text-base-100'
			: 'text-base-500 dark:text-base-400'}"
		aria-label={$i18n.t('Filter')}
		title={$i18n.t('Filter')}
	>
		<svg
			class="size-3.75"
			viewBox="0 0 16 16"
			fill="none"
			stroke="currentColor"
			stroke-width="1.5"
			stroke-linecap="round"
			aria-hidden="true"><path d="M2.5 4h11M4.5 8h7M6.5 12h3" /></svg
		>
		{#if active}
			<span class="absolute -end-0.5 -top-0.5 size-1.5 rounded-full bg-base-800 dark:bg-base-100"
			></span>
		{/if}
	</button>

	<DropdownMenu slot="content" className="w-48">
		{#each sections as section}
			{@const items = [{ value: '', label: $i18n.t('All') }, ...section.items]}
			<DropdownSub
				contentClass="select-none z-50 max-h-80 overflow-y-auto"
				maxWidth={320}
				sideOffset={6}
			>
				<button
					slot="trigger"
					type="button"
					class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] outline-hidden"
				>
					<span class="min-w-0 flex-1 truncate text-start">{section.label}</span>
					<span class="max-w-24 truncate text-base-500 dark:text-base-400"
						>{items.find((item) => item.value === section.value)?.label ?? ''}</span
					>
					<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
				</button>
				{#each items as item (item.value)}
					<button
						type="button"
						role="menuitemradio"
						aria-checked={section.value === item.value}
						on:click={() => section.onChange(item.value)}
					>
						<span class="min-w-0 flex-1 truncate text-start">{item.label}</span>
						{#if section.value === item.value}<Check className="size-3! shrink-0" />{/if}
					</button>
				{/each}
			</DropdownSub>
		{/each}
	</DropdownMenu>
</Dropdown>
