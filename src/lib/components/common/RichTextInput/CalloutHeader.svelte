<script lang="ts">
	import { getContext } from 'svelte';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';

	const i18n: any = getContext('i18n');

	export let types: string[];
	export let type = 'note';
	export let title: string | null = null;
	export let collapsed: boolean | null = null;
	export let editable = false;
	export let onChange: (attrs: Record<string, any>) => void;
	export let onToggle: () => void;

	const label = (value: string) => value[0].toUpperCase() + value.slice(1);
	// $i18n.t('Note') $i18n.t('Abstract') $i18n.t('Info') $i18n.t('Todo') $i18n.t('Tip') $i18n.t('Success') $i18n.t('Question') $i18n.t('Warning') $i18n.t('Failure') $i18n.t('Danger') $i18n.t('Bug') $i18n.t('Example') $i18n.t('Quote')
</script>

<div class="flex items-center gap-1.5 text-[0.8125rem]">
	{#if collapsed !== null || editable}
		<button
			type="button"
			class="flex size-4 shrink-0 items-center justify-center text-base-500 transition hover:text-base-800 dark:hover:text-base-200"
			aria-expanded={!collapsed}
			aria-label={collapsed ? $i18n.t('Expand') : $i18n.t('Collapse')}
			on:click={onToggle}
		>
			<ChevronRight
				className="size-3 transition-transform {collapsed ? '' : 'rotate-90'}"
				strokeWidth="2"
			/>
		</button>
	{/if}
	{#if editable}
		<Dropdown align="start" closeOnSelect>
			<button
				type="button"
				class="shrink-0 text-base-500 transition hover:text-base-800 dark:hover:text-base-200"
				aria-label={`${$i18n.t('Callout type')}: ${$i18n.t(label(type))}`}
				>{$i18n.t(label(type))}</button
			>
			<DropdownMenu slot="content" className="w-36">
				{#each types as value}
					<button
						type="button"
						role="menuitemradio"
						aria-checked={type === value}
						on:click={() => onChange({ type: value })}
					>
						<span class="flex-1 text-start">{$i18n.t(label(value))}</span>
						{#if type === value}<Check className="size-3! shrink-0" />{/if}
					</button>
				{/each}
			</DropdownMenu>
		</Dropdown>
		<input
			class="min-w-0 flex-1 bg-transparent outline-hidden placeholder:text-base-400 dark:placeholder:text-base-500"
			value={title ?? ''}
			placeholder={$i18n.t('Title')}
			aria-label={$i18n.t('Callout title')}
			on:change={(event) => onChange({ title: event.currentTarget.value || null })}
			on:keydown={(event) => {
				if (event.key === 'Enter') {
					event.preventDefault();
					event.currentTarget.blur();
				}
			}}
		/>
	{:else}
		<span class="text-base-500">{title || $i18n.t(label(type))}</span>
	{/if}
</div>
