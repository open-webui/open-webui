<script lang="ts">
	import { getContext } from 'svelte';

	const i18n = getContext<any>('i18n');

	export let minimized = false;
	export let className = '';
</script>

<button
	type="button"
	class={className}
	aria-label={minimized ? $i18n.t('Expand') : $i18n.t('Minimize')}
	title={minimized ? $i18n.t('Expand') : $i18n.t('Minimize')}
	on:click
>
	<svg
		class="size-4"
		viewBox="0 0 24 24"
		fill="none"
		stroke="currentColor"
		stroke-width="1.5"
		stroke-linecap="round"
		stroke-linejoin="round"
		aria-hidden="true"
	>
		<path
			d={minimized
				? 'M14.5 4.5h5v5M19.5 4.5l-6 6M9.5 19.5h-5v-5M4.5 19.5l6-6'
				: 'M18.5 10.5h-5v-5M13.5 10.5l6-6M5.5 13.5h5v5M10.5 13.5l-6 6'}
		/>
	</svg>
</button>
