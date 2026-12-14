<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { canUseCanvas } from '$lib/stores';

	let loaded = false;

	onMount(() => {
		if (!$canUseCanvas) {
			goto('/');
			return;
		}
		loaded = true;
	});
</script>

{#if loaded && $canUseCanvas}
	<slot />
{/if}
