<script lang="ts">
	import { Switch } from 'bits-ui';

	import { createEventDispatcher, tick, getContext } from 'svelte';
	import { settings } from '$lib/stores';

	import Tooltip from './Tooltip.svelte';
	export let state = true;
	export let disabled = false;
	export let id = '';
	export let ariaLabelledbyId = '';
	export let ariaLabel = '';
	export let tooltip = false;
	export let inherited = false;

	const i18n: any = getContext('i18n');
	const dispatch = createEventDispatcher();
</script>

<Tooltip
	content={typeof tooltip === 'string'
		? tooltip
		: typeof tooltip === 'boolean' && tooltip
			? state
				? $i18n.t('Enabled')
				: $i18n.t('Disabled')
			: ''}
	placement="top"
>
	<div class="flex items-center gap-1.5">
		{#if inherited}
			<span class="text-[0.6875rem] text-base-400 dark:text-base-600">{$i18n.t('Default')}</span>
		{/if}

		<Switch.Root
			bind:checked={state}
			{disabled}
			id={id || (ariaLabelledbyId ? `${ariaLabelledbyId}-control` : '')}
			aria-labelledby={ariaLabelledbyId || undefined}
			aria-label={ariaLabel || undefined}
			class="focus-ring relative h-4 min-h-4 w-7 shrink-0 cursor-pointer rounded-full mx-[0.0625rem] transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 {($settings?.highContrastMode ??
			false)
				? 'focus:outline focus:outline-2 focus:outline-base-800! focus:dark:outline-base-200!'
				: ''} {state
				? 'bg-base-900 dark:bg-base-0'
				: ($settings?.highContrastMode ?? false)
					? 'bg-base-600 dark:bg-base-500'
					: 'bg-base-300 dark:bg-base-700'}"
			onCheckedChange={async () => {
				await tick();
				dispatch('change', state);
			}}
		>
			<Switch.Thumb
				class="pointer-events-none absolute top-[0.125rem] block h-3 w-3 shrink-0 rounded-full transition-all duration-150 data-[state=checked]:start-[0.875rem] data-[state=checked]:bg-base-0 data-[state=checked]:dark:bg-base-1000 data-[state=unchecked]:start-[0.125rem] data-[state=unchecked]:bg-base-0 {($settings?.highContrastMode ??
				false)
					? 'data-[state=unchecked]:dark:bg-base-900'
					: 'data-[state=unchecked]:dark:bg-base-500'}"
			/>
		</Switch.Root>
	</div>
</Tooltip>
