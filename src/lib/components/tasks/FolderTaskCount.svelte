<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { config } from '$lib/stores';
	import { countFolderTasks } from '$lib/apis/tasks';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	// Tasks live only in folders, so a deleted folder takes its tasks with it, contents kept or not.
	export let folderId: string;

	let count = 0;
	$: if ($config?.features?.enable_tasks && folderId)
		void countFolderTasks(getAccessToken(), folderId)
			.then((result) => (count = result.count))
			.catch(() => (count = 0));
</script>

{#if count}
	<div class="mb-2 text-xs text-base-500">
		{$i18n.t('{{count}} tasks in this folder will be deleted too.', { count })}
	</div>
{/if}
