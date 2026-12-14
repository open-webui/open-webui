<script lang="ts">
	import { page } from '$app/stores';
	import { showSidebar } from '$lib/stores';

	import CanvasEditor from '$lib/components/canvas/CanvasEditor.svelte';
</script>

<div class="w-full h-full {$showSidebar ? 'md:max-w-[calc(100%-var(--sidebar-width))]' : ''}">
	{#key $page.params.id}
		<CanvasEditor id={$page.params.id ?? ''} />
	{/key}
</div>
