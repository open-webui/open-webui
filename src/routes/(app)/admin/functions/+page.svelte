<script>
	import { onMount } from 'svelte';
	import { config, functions } from '$lib/stores';
	import { goto } from '$app/navigation';

	import { getFunctions } from '$lib/apis/functions';
	import Functions from '$lib/components/admin/Functions.svelte';

	onMount(async () => {
		if (!$config?.features?.enable_functions) {
			await goto('/admin', { replaceState: true });
			return;
		}

		await Promise.all([
			(async () => {
				functions.set(await getFunctions(sessionStorage.token));
			})()
		]);
	});
</script>

{#if $functions !== null}
	<Functions />
{/if}
