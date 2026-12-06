<script lang="ts">
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import Emoji from '$lib/components/common/Emoji.svelte';
	import FolderIcon from '$lib/components/icons/Folder.svelte';
	import StatusIcon from '$lib/components/chat/Placeholder/FolderStatusIcon.svelte';
	import PriorityIcon from '$lib/components/chat/Placeholder/FolderPriorityIcon.svelte';
	import type { TaskGroup } from './groups';

	export let group: TaskGroup;
</script>

{#if group.status}
	<StatusIcon
		glyph={group.status.glyph}
		color={group.status.color}
		emoji={group.status.icon}
		dot={!group.status.glyph}
	/>
{:else if group.priority}
	<PriorityIcon priority={group.priority} />
{:else if group.person}
	<img
		class="size-3.5 shrink-0 rounded-full object-cover"
		src={`${WEBUI_API_BASE_URL}/users/${group.person.id}/profile/image`}
		alt=""
	/>
{:else if group.dot}
	<span class="flex size-3.5 shrink-0 items-center justify-center"
		><span class="size-2 rounded-full {group.dot}"></span></span
	>
{:else if group.folder}
	{#if group.folder.icon}
		<Emoji shortCode={group.folder.icon} className="size-3.5 shrink-0" />
	{:else}
		<FolderIcon className="size-3.5 shrink-0 text-base-400 dark:text-base-500" strokeWidth="1.75" />
	{/if}
{/if}
