<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { config } from '$lib/stores';

	let loaded = false;

	onMount(() => {
		if (!($config?.features?.enable_canvas ?? false)) {
			// If the feature is not enabled, redirect to the home page
			goto('/');
		}
		loaded = true;
	});
</script>

{#if loaded}
	<slot />
{/if}
