<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, onMount } from 'svelte';

	import { socket } from '$lib/stores';
	import { getFolderById } from '$lib/apis/folders';
	import { getTasks, type TaskPage } from '$lib/apis/tasks';
	import { openCategories } from '$lib/utils/tasks';
	import HomeTile from './HomeTile.svelte';

	export let id: string;
	export let rows: number;
	/** Wide enough for the next tasks beside the ring. */
	export let wide: boolean;

	const i18n: typeof i18nType = getContext('i18n');
	let name = '';
	let open: TaskPage | null = null;
	let done = 0;
	let unavailable = false;

	const load = async () => {
		try {
			const [folder, openPage, donePage] = await Promise.all([
				getFolderById(localStorage.token, id),
				getTasks(localStorage.token, {
					folder_id: id,
					category: openCategories,
					sort_by: 'priority'
				}),
				getTasks(localStorage.token, { folder_id: id, category: ['done'] })
			]);
			name = folder.name;
			open = openPage;
			done = donePage.total;
			unavailable = false;
		} catch {
			unavailable = true;
		}
	};
	const onEvent = (event: { data?: { type?: string } }) => {
		if (['task:changed', 'task:deleted'].includes(event?.data?.type ?? '')) load();
	};
	onMount(() => {
		$socket?.on('events', onEvent);
		load();
	});
	onDestroy(() => $socket?.off('events', onEvent));

	$: total = done + (open?.total ?? 0);
</script>

<HomeTile title={name} href="/folders/{id}">
	{#if unavailable}
		<p class="text-base-400">{$i18n.t('Unavailable')}</p>
	{:else if open}
		<div class="flex h-full items-center gap-5 {wide ? '' : 'justify-center'}">
			<!-- pathLength lets the dash be the share itself. -->
			<svg
				viewBox="0 0 36 36"
				class="h-full max-h-20 shrink-0"
				role="img"
				aria-label="{done}/{total}"
			>
				<circle
					cx="18"
					cy="18"
					r="16"
					pathLength="1"
					class="fill-none stroke-base-100 stroke-3 dark:stroke-base-800"
				/>
				{#if done}
					<circle
						cx="18"
						cy="18"
						r="16"
						pathLength="1"
						stroke-dasharray="{done / total} 1"
						stroke-linecap="round"
						transform="rotate(-90 18 18)"
						class="fill-none stroke-green-600 stroke-3"
					/>
				{/if}
				<text x="18" y="20.5" text-anchor="middle" class="fill-current text-[7px]"
					>{done}/{total}</text
				>
			</svg>
			{#if wide}
				<div class="min-w-0 flex-1 self-start">
					{#each open.tasks.slice(0, rows) as task (task.id)}
						<a href="/tasks/{task.id}" dir="auto" class="block h-[1.6875rem] truncate"
							>{task.title}</a
						>
					{/each}
				</div>
			{/if}
		</div>
	{/if}
</HomeTile>
