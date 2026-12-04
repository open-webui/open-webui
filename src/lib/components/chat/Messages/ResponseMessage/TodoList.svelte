<script lang="ts">
	import { getContext } from 'svelte';
	import { slide } from 'svelte/transition';
	import TaskListIcon from '$lib/components/icons/TaskList.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';

	const i18n = getContext('i18n');

	export let todos: Array<{ id: string; content: string; status: string }> = [];

	let collapsed = false;

	$: completedCount = todos.filter((t) => t.status === 'completed').length;
	$: totalCount = todos.length;
	$: hasActive = todos.some((t) => t.status === 'pending' || t.status === 'in_progress');
</script>

{#if todos.length > 0 && hasActive}
	<div
		class="my-2 rounded-2xl border border-base-50 dark:border-base-850 bg-base-0 dark:bg-base-900"
		transition:slide={{ duration: 200 }}
	>
		<!-- Header -->
		<div class="flex items-center justify-between px-3.5 py-2">
			<div class="flex items-center gap-1.5 text-xs text-base-600 dark:text-base-400">
				<TaskListIcon className="w-3.5 h-3.5" />
				<span>
					{completedCount}
					{$i18n.t('out of')}
					{totalCount}
					{$i18n.t('to-dos completed')}
				</span>
			</div>

			<button
				type="button"
				class="p-1 text-base-400 hover:text-base-600 dark:hover:text-base-300 transition-colors"
				on:click={() => (collapsed = !collapsed)}
				aria-label={collapsed ? $i18n.t('Expand') : $i18n.t('Collapse')}
				aria-expanded={!collapsed}
			>
				{#if collapsed}
					<ChevronUp className="w-2.5 h-2.5" />
				{:else}
					<ChevronDown className="w-2.5 h-2.5" />
				{/if}
			</button>
		</div>

		<!-- To-do list -->
		{#if !collapsed}
			<div
				class="max-h-[25vh] overflow-y-auto px-3.5 pb-2.5 space-y-0.5"
				transition:slide={{ duration: 150 }}
			>
				{#each todos as todo, idx (todo.id)}
					<div class="flex items-start gap-2 py-0.5 text-xs">
						<span class="flex-shrink-0 mt-0.5 text-base-400 dark:text-base-500">
							{#if todo.status === 'completed'}
								<svg
									class="w-3.5 h-3.5"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="2.5"
								>
									<path d="M5 13l4 4L19 7" stroke-linecap="round" stroke-linejoin="round" />
								</svg>
							{:else if todo.status === 'in_progress'}
								<svg
									class="w-3.5 h-3.5 animate-spin"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="2.5"
								>
									<path d="M12 3a9 9 0 1 0 9 9" stroke-linecap="round" />
								</svg>
							{:else if todo.status === 'cancelled'}
								<svg
									class="w-3.5 h-3.5"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="2"
								>
									<circle cx="12" cy="12" r="9" stroke-dasharray="4 3" />
								</svg>
							{:else}
								<svg
									class="w-3.5 h-3.5"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="2"
								>
									<circle cx="12" cy="12" r="9" />
								</svg>
							{/if}
						</span>
						<span
							class="line-clamp-2 {todo.status === 'completed'
								? 'line-through text-base-400 dark:text-base-500'
								: todo.status === 'cancelled'
									? 'line-through text-base-400 dark:text-base-600'
									: 'text-base-700 dark:text-base-300'}"
						>
							{idx + 1}. {todo.content}
						</span>
					</div>
				{/each}
			</div>
		{/if}
	</div>
{/if}
