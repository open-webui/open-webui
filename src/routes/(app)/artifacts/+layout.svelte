<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { canUseArtifacts } from '$lib/stores';

	let loaded = false;

	onMount(() => {
		if (!$canUseArtifacts) {
			goto('/');
			return;
		}
		loaded = true;
	});
</script>

{#if loaded && $canUseArtifacts}
	<slot />
{/if}
