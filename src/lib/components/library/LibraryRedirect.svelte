<script lang="ts">
	import { getPageContext } from '$lib/utils/page';
	const { goto, url: pageUrl } = getPageContext();

	import { canUseCanvas, config, user } from '$lib/stores';
	import { onMount } from 'svelte';

	onMount(() => {
		const canViewNotes =
			$config?.features?.enable_notes &&
			($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true));

		// The old /notes and /canvases lists open their Library section, query and all.
		if ($pageUrl.pathname === '/notes' && canViewNotes) {
			goto(`/library/notes${$pageUrl.search}`, { replaceState: true });
		} else if ($pageUrl.pathname === '/canvases' && $canUseCanvas) {
			goto('/library/canvases', { replaceState: true });
		} else if (canViewNotes) {
			goto('/library/notes', { replaceState: true });
		} else if ($canUseCanvas) {
			goto('/library/canvases', { replaceState: true });
		} else {
			goto('/', { replaceState: true });
		}
	});
</script>
