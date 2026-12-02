<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { onMount } from 'svelte';
	import { parseSettingsPath } from '$lib/utils/settings-routes';

	// Opened directly (link, bookmark or refresh): load the app with settings open on this tab.
	onMount(() => {
		const request = parseSettingsPath($page.url.pathname) ?? { tab: 'general' };
		const params = new URLSearchParams($page.url.searchParams);
		params.set('settings', request.tab);
		if (request.itemId) params.set('item', request.itemId);
		goto(`/?${params.toString()}`, { replaceState: true });
	});
</script>
