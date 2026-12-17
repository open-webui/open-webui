<script lang="ts">
	import { page } from '$app/stores';
	import { showSidebar } from '$lib/stores';

	import Artifact from '$lib/components/artifacts/Artifact.svelte';
</script>

<div class="w-full h-full {$showSidebar ? 'md:max-w-[calc(100%-var(--sidebar-width))]' : ''}">
	{#key $page.params.id}
		<Artifact id={$page.params.id ?? ''} />
	{/key}
</div>
