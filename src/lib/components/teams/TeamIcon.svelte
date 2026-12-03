<script lang="ts">
	import Emoji from '$lib/components/common/Emoji.svelte';
	import Group from '$lib/components/icons/Group.svelte';

	// A team shows its emoji, or the people icon, the way a folder shows its emoji or the folder icon.
	export let team: { meta?: { icon?: string | null } | null };
	export let className = 'size-4';
</script>

{#if team.meta?.icon}
	<Emoji shortCode={team.meta.icon} className="{className} shrink-0" />
{:else}
	<Group className="{className} shrink-0" strokeWidth="1.5" />
{/if}
