<script lang="ts">
	import { getContext } from 'svelte';
	import { settings } from '$lib/stores';
	import type { Task, TaskPriority } from '$lib/apis/tasks';
	import { NO_PRIORITY, priorityDefs, priorityKey, type FolderPriority } from '$lib/utils/folders';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import PriorityIcon from '$lib/components/chat/Placeholder/FolderPriorityIcon.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let task: Pick<Task, 'title' | 'priority'>;
	export let disabled = false;
	export let show = false;
	export let labeled = false;
	export let onChange: (priority: TaskPriority | null) => void;

	$: defs = priorityDefs((key) => $i18n.t(key));
	$: current = priorityKey(task.priority);
	$: label = defs.find((item) => item.id === current)?.name ?? '';

	const pick = (priority: FolderPriority) => {
		if (priority !== current) onChange(priority === NO_PRIORITY ? null : priority);
	};
</script>

{#if disabled}
	<span class="flex shrink-0 items-center gap-1.5" title={label}>
		<span class="flex size-5 items-center justify-center"><PriorityIcon priority={current} /></span>
		{#if labeled}<span class="truncate text-xs">{label}</span>{/if}
	</span>
{:else}
	<Dropdown bind:show align="start" closeOnSelect>
		<button
			type="button"
			class="flex shrink-0 items-center gap-1.5 rounded-md transition-colors {labeled
				? 'h-6 px-1 text-xs hover:text-base-900 dark:hover:text-base-0'
				: `${($settings?.highContrastMode ?? false) ? 'size-6' : 'size-5'} justify-center hover:bg-base-100 dark:hover:bg-base-800`}"
			aria-label={$i18n.t('Priority for {{title}}: {{priority}}', {
				title: task.title,
				priority: label
			})}
			title={labeled ? undefined : label}
		>
			<PriorityIcon priority={current} />
			{#if labeled}<span class="truncate">{label}</span>{/if}
		</button>
		<DropdownMenu slot="content" className="w-40">
			{#each defs as item (item.id)}
				<button
					type="button"
					role="menuitemradio"
					aria-checked={current === item.id}
					on:click={() => pick(item.id)}
				>
					<PriorityIcon priority={item.id} />
					<span class="min-w-0 flex-1 truncate text-start">{item.name}</span>
					{#if current === item.id}<Check className="size-3! shrink-0" />{/if}
				</button>
			{/each}
		</DropdownMenu>
	</Dropdown>
{/if}
