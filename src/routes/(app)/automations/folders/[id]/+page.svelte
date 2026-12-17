<script lang="ts">
	import FolderAutomationsPage from '$lib/components/automations/FolderAutomationsPage.svelte';
	import { page } from '$app/stores';
</script>

{#key $page.params.id}
	<FolderAutomationsPage id={$page.params.id ?? ''} />
{/key}
