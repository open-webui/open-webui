<script lang="ts">
	import { goto } from '$app/navigation';
	import { onMount } from 'svelte';

	// The admin pages moved into Settings.
	onMount(() => {
		goto('/settings/admin/functions', { replaceState: true });
	});
</script>
