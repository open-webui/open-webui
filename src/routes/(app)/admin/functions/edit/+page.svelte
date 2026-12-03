<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { onMount } from 'svelte';

	// Editing a function moved into Settings.
	onMount(() => {
		const id = $page.url.searchParams.get('id');
		goto(id ? `/settings/admin/functions/${encodeURIComponent(id)}` : '/settings/admin/functions', {
			replaceState: true
		});
	});
</script>
