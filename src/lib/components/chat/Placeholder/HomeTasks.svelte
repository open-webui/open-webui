<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, onMount } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { socket } from '$lib/stores';
	import { getTasks, updateTaskById, type Task, type TaskPage } from '$lib/apis/tasks';
	import { isOverdue, openCategories } from '$lib/utils/tasks';
	import TaskDueDate from '$lib/components/tasks/TaskDueDate.svelte';
	import TaskStatus from '$lib/components/tasks/TaskStatus.svelte';
	import HomeTile from './HomeTile.svelte';

	export let rows: number;

	const i18n: typeof i18nType = getContext('i18n');
	let page: TaskPage | null = null;

	const load = async () => {
		page = await getTasks(getAccessToken(), {
			assigned_to_me: true,
			category: openCategories,
			sort_by: 'due_date',
			sort_dir: 'asc'
		}).catch(() => null);
	};
	const update = async (task: Task, changes: { status?: string; due_date?: string | null }) => {
		await updateTaskById(getAccessToken(), task.id, changes).catch((error) =>
			toast.error(`${error}`)
		);
		load();
	};

	const onEvent = (event: { data?: { type?: string } }) => {
		if (['task:changed', 'task:deleted'].includes(event?.data?.type ?? '')) load();
	};
	onMount(() => {
		$socket?.on('events', onEvent);
		load();
	});
	onDestroy(() => $socket?.off('events', onEvent));
</script>

<HomeTile title={$i18n.t('Tasks')} href="/tasks" aside={page?.total ? `${page.total}` : ''}>
	{#each (page?.tasks ?? []).slice(0, rows) as task (task.id)}
		<div class="flex h-[1.6875rem] items-center gap-2">
			<TaskStatus
				{task}
				disabled={!task.write_access}
				onChange={(status) => update(task, { status })}
			/>
			<a href="/tasks/{task.id}" dir="auto" class="min-w-0 flex-1 truncate">{task.title}</a>
			<TaskDueDate
				date={task.due_date}
				hideEmpty
				disabled={!task.write_access}
				overdue={isOverdue(task)}
				onChange={(due_date) => update(task, { due_date })}
			/>
		</div>
	{:else}
		{#if page}
			<p class="text-base-400 dark:text-base-500">{$i18n.t('No open tasks')}</p>
		{/if}
	{/each}
</HomeTile>
