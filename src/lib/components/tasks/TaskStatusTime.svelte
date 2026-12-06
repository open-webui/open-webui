<script lang="ts">
	import { getContext } from 'svelte';
	import type { Task } from '$lib/apis/tasks';
	import { taskStatusSince, taskStatuses } from '$lib/utils/tasks';
	import FolderStatusTime from '$lib/components/chat/Placeholder/FolderStatusTime.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let task: Task;
	export let className = '';
</script>

<!-- "3d" with the chats' breakdown tooltip: how long the task has been in its status. -->
<FolderStatusTime
	chat={{
		status: task.status,
		status_since: taskStatusSince(task),
		status_entered_at: task.status_at,
		status_durations: task.status_durations ?? {}
	}}
	statuses={taskStatuses(task.folder?.statuses, (key) => $i18n.t(key))}
	{className}
/>
