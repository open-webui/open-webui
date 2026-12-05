<script lang="ts">
	import { goto } from '$app/navigation';
	import { onMount } from 'svelte';

	// The admin pages moved into Settings.
	onMount(() => {
		goto('/settings/admin/evaluations', { replaceState: true });
	});
</script>
