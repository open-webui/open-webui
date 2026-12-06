<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { onMount } from 'svelte';

	// The admin pages moved into Settings; /admin/users/groups?id=<id> opens that group.
	onMount(() => {
		const id = $page.url.searchParams.get('id');
		goto(
			$page.params.tab === 'groups'
				? `/settings/admin/groups${id ? `/${encodeURIComponent(id)}` : ''}`
				: '/settings/admin/users',
			{ replaceState: true }
		);
	});
</script>
