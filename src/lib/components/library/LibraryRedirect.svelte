<script lang="ts">
	import { getPageContext } from '$lib/utils/page';
	const { goto, url: pageUrl } = getPageContext();

	import { config, user } from '$lib/stores';
	import { onMount } from 'svelte';

	onMount(() => {
		const canViewNotes =
			$config?.features?.enable_notes &&
			($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true));
		const canViewCanvases = $config?.features?.enable_canvas;

		// The old /notes and /canvases lists open their Library section, query and all.
		if ($pageUrl.pathname === '/notes' && canViewNotes) {
			goto(`/library/notes${$pageUrl.search}`, { replaceState: true });
		} else if ($pageUrl.pathname === '/canvases' && canViewCanvases) {
			goto('/library/canvases', { replaceState: true });
		} else if (canViewNotes) {
			goto('/library/notes', { replaceState: true });
		} else if (canViewCanvases) {
			goto('/library/canvases', { replaceState: true });
		} else {
			goto('/', { replaceState: true });
		}
	});
</script>
