<script lang="ts">
	import { getContext } from 'svelte';
	import type { Task } from '$lib/apis/tasks';
	import { dueTone, formatDue } from '$lib/utils/tasks';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import PriorityIcon from '$lib/components/chat/Placeholder/FolderPriorityIcon.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import TaskGroupIcon from './TaskGroupIcon.svelte';
	import TaskStatusTime from './TaskStatusTime.svelte';
	import FolderTags from '$lib/components/chat/Placeholder/FolderTags.svelte';
	import type { TaskGroup } from './groups';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let groups: TaskGroup[];
	export let inFolder = false;
	export let loading = false;
	export let hasMore = false;
	export let onOpen: (task: Task) => void;
	// Dropping a card into a column sets what that column stands for.
	export let onDrop: (task: Task, group: TaskGroup) => void;
	export let onMore: () => void;

	let dragged: Task | null = null;
	let over: string | null = null;

	const drop = (group: TaskGroup) => {
		const task = dragged;
		dragged = null;
		over = null;
		if (task && group.set && !group.tasks.some((item) => item.id === task.id)) onDrop(task, group);
	};
</script>

<div class="flex h-full min-h-0 gap-2 overflow-x-auto px-3 pb-4">
	{#each groups as group (group.id)}
		<!-- svelte-ignore a11y_no_static_element_interactions -->
		<section
			class="flex w-64 shrink-0 flex-col rounded-2xl transition-colors {over === group.id
				? 'bg-base-50 dark:bg-base-850/50'
				: ''}"
			aria-label={group.label}
			on:dragover={(event) => {
				if (!dragged || !group.set) return;
				event.preventDefault();
				over = group.id;
			}}
			on:dragleave={() => (over = over === group.id ? null : over)}
			on:drop|preventDefault={() => drop(group)}
		>
			<header class="flex h-8 shrink-0 items-center gap-2 px-2">
				<TaskGroupIcon {group} />
				<h3 class="truncate text-xs text-base-700 dark:text-base-200">{group.label}</h3>
				<span class="text-xs text-base-400 tabular-nums dark:text-base-500"
					>{group.tasks.length}</span
				>
			</header>
			<ul class="flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto px-1 pb-2">
				{#each group.tasks as task (task.id)}
					<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
					<li
						class="flex cursor-pointer flex-col gap-1.5 rounded-xl border border-base-100 bg-base-0 px-3 py-2 transition-colors hover:border-base-200 dark:border-base-850 dark:bg-base-900 dark:hover:border-base-800 {dragged?.id ===
						task.id
							? 'opacity-50'
							: ''}"
						draggable={!!task.write_access}
						on:dragstart={(event) => {
							dragged = task;
							event.dataTransfer?.setData('text/plain', task.title);
						}}
						on:dragend={() => {
							dragged = null;
							over = null;
						}}
						on:click={() => onOpen(task)}
					>
						<div class="text-xs text-base-400 dark:text-base-500">
							{inFolder || !task.folder ? `#${task.number}` : `${task.folder.name} #${task.number}`}
						</div>
						<div class="line-clamp-2 text-[0.8125rem] leading-5 text-base-800 dark:text-base-100">
							{task.title}
						</div>
						<div class="flex items-center gap-2">
							<TaskStatusTime {task} />
							{#if task.priority}<PriorityIcon priority={task.priority} />{/if}
							{#if task.due_date}
								<span class="text-xs tabular-nums {dueTone(task.due_date)}"
									>{formatDue(task.due_date)}</span
								>
							{/if}
							{#if task.tags?.length}
								<FolderTags resourceType="tasks" chat={task} editable={false} />
							{/if}
							{#if task.assignee}
								<img
									class="ml-auto size-4 shrink-0 rounded-full object-cover"
									src={`${WEBUI_API_BASE_URL}/users/${task.assignee.id}/profile/image`}
									alt={task.assignee.name}
									title={task.assignee.name}
								/>
							{/if}
						</div>
					</li>
				{/each}
			</ul>
		</section>
	{/each}
</div>
{#if loading}
	<div class="flex justify-center py-2"><Spinner className="size-4" /></div>
{:else if hasMore}
	<div class="flex justify-center py-2">
		<button
			type="button"
			class="text-xs text-base-500 hover:text-base-800 dark:text-base-400 dark:hover:text-base-100"
			on:click={onMore}>{$i18n.t('Load more')}</button
		>
	</div>
{/if}
