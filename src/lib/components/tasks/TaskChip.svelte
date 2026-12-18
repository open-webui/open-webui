<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { getTaskById, type Task } from '$lib/apis/tasks';
	import { taskStatusDef } from '$lib/utils/tasks';
	import StatusIcon from '$lib/components/chat/Placeholder/FolderStatusIcon.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	// The task a chat was started from, linking back to it.
	export let id: string;

	let task: Task | null = null;
	$: void getTaskById(getAccessToken(), id)
		.then((next) => (task = next))
		.catch(() => (task = null));
	$: def = task ? taskStatusDef(task, (key) => $i18n.t(key)) : null;
</script>

{#if task}
	<a
		href={`/tasks/${task.id}`}
		class="flex max-w-56 min-w-0 shrink items-center gap-1.5 rounded-lg px-1.5 py-0.5 text-xs text-base-500 transition-colors hover:text-base-800 dark:text-base-400 dark:hover:text-base-100"
		title={`#${task.number} ${task.title}`}
	>
		<StatusIcon
			glyph={def?.glyph}
			color={def?.color}
			emoji={def?.icon}
			dot={!!def && !def.glyph}
			className="size-3"
		/>
		<span class="shrink-0 tabular-nums">#{task.number}</span>
		<span class="min-w-0 truncate">{task.title}</span>
	</a>
{/if}
