<script lang="ts">
	import { createEventDispatcher } from 'svelte';
	import { settings } from '$lib/stores';
	const dispatch = createEventDispatcher();

	export let state = 'unchecked';
	export let indeterminate = false;
	export let disabled = false;
	export let ariaLabel = '';

	export let disabledClassName = 'opacity-50 cursor-not-allowed';

	let _state = 'unchecked';

	$: _state = state;
</script>

<button
	class="focus-ring outline -outline-offset-1 outline-[1.5px] {state === 'unchecked' &&
	($settings?.highContrastMode ?? false)
		? 'outline-base-600'
		: 'outline-base-200'} dark:outline-base-600 {state !== 'unchecked'
		? 'bg-base-1000 outline-base-1000 '
		: ($settings?.highContrastMode ?? false)
			? 'hover:bg-base-50 dark:hover:bg-base-800'
			: 'hover:outline-base-500 hover:bg-base-50 dark:hover:bg-base-800'} text-white transition-all rounded-sm inline-block w-3.5 h-3.5 relative {disabled
		? disabledClassName
		: ''}"
	on:click={() => {
		if (disabled) return;

		if (_state === 'unchecked') {
			_state = 'checked';
			dispatch('change', _state);
		} else if (_state === 'checked') {
			_state = 'unchecked';
			if (!indeterminate) {
				dispatch('change', _state);
			}
		} else if (indeterminate) {
			_state = 'checked';
			dispatch('change', _state);
		}
	}}
	type="button"
	role="checkbox"
	aria-checked={indeterminate && _state !== 'checked' ? 'mixed' : _state === 'checked'}
	aria-label={ariaLabel || undefined}
	{disabled}
	{...$$restProps}
>
	<div class="top-0 start-0 absolute w-full flex justify-center">
		{#if _state === 'checked'}
			<svg
				class="w-3.5 h-3.5"
				aria-hidden="true"
				xmlns="http://www.w3.org/2000/svg"
				fill="none"
				viewBox="0 0 24 24"
			>
				<path
					stroke="currentColor"
					stroke-linecap="round"
					stroke-linejoin="round"
					stroke-width="3"
					d="m5 12 4.7 4.5 9.3-9"
				/>
			</svg>
		{:else if indeterminate}
			<svg
				class="w-3 h-3.5 text-base-800 dark:text-base-0"
				aria-hidden="true"
				xmlns="http://www.w3.org/2000/svg"
				fill="none"
				viewBox="0 0 24 24"
			>
				<path
					stroke="currentColor"
					stroke-linecap="round"
					stroke-linejoin="round"
					stroke-width="3"
					d="M5 12h14"
				/>
			</svg>
		{/if}
	</div>

	<!-- {checked} -->
</button>
