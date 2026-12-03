<script lang="ts">
	import { goto } from '$app/navigation';
	import { onMount } from 'svelte';

	// Creating a function moved into Settings, which still takes a function shared from openwebui.com.
	onMount(() => {
		goto('/settings/admin/functions/create', { replaceState: true });
	});
</script>
