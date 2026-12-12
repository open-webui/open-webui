<script lang="ts">
	import { getContext } from 'svelte';
	import { user } from '$lib/stores';
	import type { Task, TaskChanges } from '$lib/apis/tasks';
	import type { CustomStatus } from '$lib/utils/folders';
	import { isOverdue, taskLabel } from '$lib/utils/tasks';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import TaskStatus from './TaskStatus.svelte';
	import TaskStatusTime from './TaskStatusTime.svelte';
	import FolderTags from '$lib/components/chat/Placeholder/FolderTags.svelte';
	import TaskPriority from './TaskPriority.svelte';
	import TaskAssignee from './TaskAssignee.svelte';
	import ChatParticipants from '$lib/components/common/ChatParticipants.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { formatDateDetails, formatShortDate } from '$lib/utils';
	import TaskDueDate from './TaskDueDate.svelte';
	import TaskGroupIcon from './TaskGroupIcon.svelte';
	import type { TaskGroup } from './groups';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let groups: TaskGroup[];
	// On a folder page tasks show as #12; elsewhere with their folder's name.
	export let inFolder = false;
	export let showPriority = true;
	export let collapsed: Record<string, boolean> = {};
	export let loading = false;
	export let hasMore = false;
	export let onCollapse: (id: string) => void;
	export let onUpdate: (task: Task, changes: TaskChanges) => void;
	export let onOpen: (task: Task) => void;
	export let onMore: () => void;
	export let onManageStatuses: ((task: Task, statuses: CustomStatus[]) => void) | null = null;

	let container: HTMLElement;
	// Wide enough for the longest "#12" in the list, so the numbers line up without a gap.
	$: longest = Math.max(0, ...groups.flatMap((group) => group.tasks.map((task) => task.number)));
	$: numberWidth = `${String(longest).length + 1}ch`;
	// The picker a key opened on the focused row: s status, p priority, a assignee.
	let picker: { id: string; kind: 'status' | 'priority' | 'assignee' } | null = null;

	const focusedTask = (target: EventTarget | null) => {
		const id = (target as HTMLElement | null)?.closest<HTMLElement>('[data-task-row]')?.dataset
			.taskRow;
		return groups.flatMap((group) => group.tasks).find((task) => task.id === id);
	};

	// Linear's keys: j/k move, Enter opens, s/p/a open a picker, i assigns to me.
	function keys(event: KeyboardEvent) {
		if (event.metaKey || event.ctrlKey || event.altKey || event.isComposing) return;
		const target = event.target as HTMLElement;
		if (!target.matches('[data-task-row]')) return;
		const steps: Record<string, number> = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 };
		if (steps[event.key]) {
			const rows = [...container.querySelectorAll<HTMLElement>('[data-task-row]')];
			const next = rows[rows.indexOf(target) + steps[event.key]];
			if (!next) return;
			event.preventDefault();
			next.focus();
			next.scrollIntoView({ block: 'nearest' });
			return;
		}
		const task = focusedTask(target);
		if (!task) return;
		if (event.key === 'Enter') {
			event.preventDefault();
			onOpen(task);
		} else if (!task.write_access) {
			return;
		} else if (event.key === 's' || event.key === 'p' || event.key === 'a') {
			event.preventDefault();
			picker = {
				id: task.id,
				kind: ({ s: 'status', p: 'priority', a: 'assignee' } as const)[event.key]
			};
		} else if (event.key === 'i' && $user && task.assignee_id !== $user.id) {
			event.preventDefault();
			onUpdate(task, { assignee_id: $user.id });
		}
	}

	const open = (event: MouseEvent, task: Task) => {
		if ((event.target as Element).closest('a, button, input, [role="menu"]')) return;
		if (window.getSelection()?.toString()) return;
		onOpen(task);
	};

	$: pickerOpen = (task: Task, kind: string) => picker?.id === task.id && picker.kind === kind;
</script>

<!-- svelte-ignore a11y-no-static-element-interactions -->
<div
	bind:this={container}
	class="scrollbar-hidden h-full min-h-0 min-w-0 overflow-y-auto px-3 @container"
	style="padding-bottom: 1.5rem"
	on:keydown={keys}
>
	{#each groups as group (group.id)}
		{#if group.label}
			<!-- The whole header toggles the group, as a heading wrapping its button (the disclosure pattern). -->
			<h3 class="sticky top-0 z-[1] mt-1.5 first:mt-0">
				<button
					type="button"
					class="group-header group/header flex h-8 w-full items-center gap-2 rounded-xl pe-3 ps-2 text-start backdrop-blur-md"
					aria-expanded={!collapsed[group.id]}
					aria-label={collapsed[group.id]
						? $i18n.t('Expand {{name}}', { name: group.label })
						: $i18n.t('Collapse {{name}}', { name: group.label })}
					on:click={() => onCollapse(group.id)}
				>
					<span
						class="flex size-5 items-center justify-center text-base-400 transition-colors group-hover/header:text-base-700 dark:text-base-500 dark:group-hover/header:text-base-200"
					>
						<ChevronRight
							className="size-3 transition-transform {collapsed[group.id] ? '' : 'rotate-90'}"
							strokeWidth="2"
						/>
					</span>
					<TaskGroupIcon {group} />
					<span class="text-xs text-base-700 dark:text-base-200">{group.label}</span>
					<span class="text-xs text-base-400 tabular-nums dark:text-base-500"
						>{group.tasks.length}</span
					>
				</button>
			</h3>
		{/if}

		{#if !collapsed[group.id]}
			<ul class="py-0.5" aria-label={group.label || $i18n.t('Tasks')}>
				{#each group.tasks as task (task.id)}
					{@const editable = !!task.write_access}
					<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions, a11y_no_noninteractive_tabindex -->
					<li
						data-task-row={task.id}
						tabindex="0"
						class="group flex cursor-pointer items-center gap-2 rounded-xl px-3 py-1.5 transition-colors outline-none hover:bg-base-50 focus:bg-base-50 dark:hover:bg-base-850/50 dark:focus:bg-base-850/50"
						on:click={(event) => open(event, task)}
					>
						<div class="flex shrink-0 items-center gap-1">
							{#if showPriority}
								<TaskPriority
									{task}
									disabled={!editable}
									show={pickerOpen(task, 'priority')}
									onChange={(priority) => onUpdate(task, { priority })}
								/>
							{/if}
							<span
								class="me-1.5 shrink-0 text-xs text-base-400 tabular-nums dark:text-base-500"
								style="min-width: {numberWidth}">#{task.number}</span
							>
							<!-- Status and its time sit as close as in chat lists. -->
							<div class="flex items-center gap-0.5">
								<TaskStatus
									{task}
									disabled={!editable}
									show={pickerOpen(task, 'status')}
									onChange={(status) => onUpdate(task, { status })}
									onManage={onManageStatuses
										? (statuses) => onManageStatuses?.(task, statuses)
										: null}
								/>
								<!-- Fixed width keeps titles aligned across rows, as in chat lists. -->
								<span class="flex w-6 shrink-0"><TaskStatusTime {task} /></span>
							</div>
						</div>
						<div class="flex min-w-0 flex-1 items-center gap-2">
							{#if !inFolder && task.folder}
								<span class="shrink-0 text-xs text-base-400 dark:text-base-500"
									>{task.folder.name}</span
								>
							{/if}
							<span
								class="min-w-0 truncate text-[0.8125rem] leading-5 text-base-800 dark:text-base-100"
								title={`${taskLabel(task, inFolder)} ${task.title}`}>{task.title}</span
							>
						</div>
						<div class="flex shrink-0 items-center gap-2">
							<!-- Tags where chat lists show theirs; open task lists refresh when they change. -->
							<div class="hidden @md:flex">
								<FolderTags resourceType="tasks" chat={task} folderId={task.folder_id} {editable} />
							</div>
							<TaskDueDate
								date={task.due_date}
								overdue={isOverdue(task)}
								disabled={!editable}
								hideEmpty
								onChange={(due_date) => onUpdate(task, { due_date })}
							/>
							<TaskAssignee
								folderId={task.folder_id}
								assignee={task.assignee}
								disabled={!editable}
								show={pickerOpen(task, 'assignee')}
								onChange={(person) => onUpdate(task, { assignee_id: person?.id ?? null })}
							/>
							<!-- After the assignee, the creator, shown as chat rows show their owner. -->
							{#if task.user}
								<div
									class="hidden @sm:flex"
									title={$i18n.t('Created by {{name}}', { name: task.user.name })}
								>
									<ChatParticipants owner={task.user} />
								</div>
							{/if}
							<!-- Updated, as chat rows show it; created beside it on wider lists. -->
							<Tooltip
								as="span"
								className="hidden shrink-0 @lg:flex"
								placement="top-end"
								content={`${$i18n.t('Created')} · ${formatDateDetails(task.created_at, $i18n.language)}`}
							>
								<time
									class="w-14 text-end text-[0.6875rem] text-base-400 tabular-nums dark:text-base-500"
									datetime={new Date(task.created_at * 1000).toISOString()}
									>{formatShortDate(task.created_at, $i18n.language)}</time
								>
							</Tooltip>
							<Tooltip
								as="span"
								className="flex shrink-0"
								placement="top-end"
								content={`${$i18n.t('Updated')} · ${formatDateDetails(task.updated_at, $i18n.language)}`}
							>
								<time
									class="w-14 text-end text-[0.6875rem] text-base-400 tabular-nums dark:text-base-500"
									datetime={new Date(task.updated_at * 1000).toISOString()}
									>{formatShortDate(task.updated_at, $i18n.language)}</time
								>
							</Tooltip>
						</div>
					</li>
				{/each}
			</ul>
		{/if}
	{/each}

	{#if loading}
		<div class="flex justify-center py-3"><Spinner className="size-4" /></div>
	{:else if hasMore}
		<div class="flex justify-center py-2">
			<button
				type="button"
				class="text-xs text-base-500 hover:text-base-800 dark:text-base-400 dark:hover:text-base-100"
				on:click={onMore}>{$i18n.t('Load more')}</button
			>
		</div>
	{/if}
</div>

<style>
	/* A translucent tint, so the frosted header picks up the page background, as in chat lists. */
	.group-header {
		background: color-mix(in oklab, var(--color-base-50) 80%, transparent);
	}
	:global(.dark) .group-header {
		background: color-mix(in oklab, var(--color-base-850) 60%, transparent);
	}
</style>
