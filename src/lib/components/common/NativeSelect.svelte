<script lang="ts">
	import { createEventDispatcher } from 'svelte';

	const dispatch = createEventDispatcher();

	export let value = '';
	export let options: ({ label?: string; value: string } | string)[] = [];
	export let placeholder = '';
	export let className = '';
	export let required = false;
	export let ariaLabel = '';
</script>

<select
	class={className}
	aria-label={ariaLabel || undefined}
	bind:value
	{required}
	on:change={() => {
		dispatch('change', value);
	}}
>
	{#if placeholder}
		<option value="" disabled>{placeholder}</option>
	{/if}

	{#each options as option}
		{@const optionValue = typeof option === 'object' && option !== null ? option.value : option}
		{@const optionLabel =
			typeof option === 'object' && option !== null ? (option.label ?? option.value) : option}
		<option value={optionValue} selected={optionValue === value}>{optionLabel}</option>
	{/each}
</select>
