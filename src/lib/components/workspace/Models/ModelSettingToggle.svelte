<script lang="ts">
	import { createEventDispatcher } from 'svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	export let label = '';
	export let ariaLabel = '';
	export let description = '';
	export let checked = false;
	export let disabled = false;
	const dispatch = createEventDispatcher<{ change: boolean }>();
	const change = (value: boolean) => {
		if (disabled) return;
		checked = value;
		dispatch('change', checked);
	};
</script>

<div
	class="flex min-h-8 items-center justify-between gap-3 px-1 text-xs font-normal text-base-900 dark:text-base-100"
>
	<Tooltip content={description} placement="top-start">
		<button
			type="button"
			class="text-start font-normal disabled:opacity-50 {description
				? 'cursor-help underline decoration-dotted decoration-base-400/70 underline-offset-4 dark:decoration-base-500'
				: 'disabled:cursor-default'}"
			{disabled}
			aria-label={ariaLabel || undefined}
			on:click={() => change(!checked)}>{label}</button
		>
	</Tooltip>
	<Switch
		state={checked}
		{disabled}
		ariaLabel={ariaLabel || label}
		on:change={(e) => change(e.detail)}
	/>
</div>
