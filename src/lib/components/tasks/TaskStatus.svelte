<script lang="ts">
	import { getContext } from 'svelte';
	import { settings } from '$lib/stores';
	import type { Task } from '$lib/apis/tasks';
	import type { CustomStatus } from '$lib/utils/folders';
	import { taskStatusSince, taskStatuses } from '$lib/utils/tasks';
	import { formatElapsed } from '$lib/utils';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import StatusIcon from '$lib/components/chat/Placeholder/FolderStatusIcon.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let task: Task;
	export let disabled = false;
	export let show = false;
	// With the status name beside the icon, as in the task page's rail.
	export let labeled = false;
	export let onChange: (status: string) => void;
	// "Edit statuses…" for people who may change the folder's statuses.
	export let onManage: ((statuses: CustomStatus[]) => void) | null = null;

	$: statuses = taskStatuses(task.folder?.statuses, (key) => $i18n.t(key));
	$: current = statuses.find((item) => item.id === task.status);
	// "In progress · 3 days", as the chats' status picker says it.
	// The composer's draft has no time in status yet.
	$: tip = task.status_at
		? `${current?.name ?? task.status} · ${formatElapsed(taskStatusSince(task), $i18n.language)}`
		: current?.name;
</script>

{#snippet icon(item: CustomStatus | undefined)}
	<StatusIcon
		glyph={item?.glyph}
		color={item?.color}
		emoji={item?.icon}
		dot={!!item && !item.glyph}
	/>
{/snippet}

{#if disabled}
	<span class="flex shrink-0 items-center gap-1.5" title={tip}>
		<span class="flex size-5 items-center justify-center">{@render icon(current)}</span>
		{#if labeled}<span class="truncate text-xs">{current?.name ?? task.status}</span>{/if}
	</span>
{:else}
	<Dropdown bind:show align="start" closeOnSelect>
		<button
			type="button"
			class="flex shrink-0 items-center gap-1.5 rounded-md transition-colors {labeled
				? 'h-6 px-1 text-xs hover:text-base-900 dark:hover:text-base-0'
				: `${($settings?.highContrastMode ?? false) ? 'size-6' : 'size-5'} justify-center hover:bg-base-100 dark:hover:bg-base-800`}"
			aria-label={$i18n.t('Status for {{title}}: {{status}}', {
				title: task.title,
				status: current?.name ?? task.status
			})}
			title={labeled ? undefined : tip}
		>
			{@render icon(current)}
			{#if labeled}<span class="truncate">{current?.name ?? task.status}</span>{/if}
		</button>
		<DropdownMenu slot="content" className="w-44">
			{#each statuses as item (item.id)}
				<button
					type="button"
					role="menuitemradio"
					aria-checked={task.status === item.id}
					on:click={() => {
						if (task.status !== item.id) onChange(item.id);
					}}
				>
					{@render icon(item)}
					<span class="min-w-0 flex-1 truncate text-start">{item.name}</span>
					{#if task.status === item.id}<Check className="size-3! shrink-0" />{/if}
				</button>
			{/each}
			{#if onManage}
				<hr class="border-base-50/30 dark:border-base-800/30" />
				<button type="button" on:click={() => onManage?.(statuses)}>
					<Icon name="pencil" class="size-3.5" />{$i18n.t('Edit statuses…')}
				</button>
			{/if}
		</DropdownMenu>
	</Dropdown>
{/if}
