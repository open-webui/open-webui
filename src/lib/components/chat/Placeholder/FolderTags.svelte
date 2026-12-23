<script lang="ts">
	import { getContext } from 'svelte';
	import type { Readable } from 'svelte/store';
	import type { CanEditChat, WorkspaceChat } from '$lib/utils/folders';
	import { tagDot, type FolderTag } from '$lib/utils/tags';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import TagIcon from '$lib/components/icons/Tag.svelte';
	import TagPicker from '$lib/components/chat/TagPicker.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const canEdit = getContext<Readable<CanEditChat> | undefined>('folder-can-edit');

	export let chat: Pick<WorkspaceChat, 'id' | 'title' | 'tags'>;
	export let max = 2;
	/** A notes or tasks list passes its notes or tasks here; it says who may edit with `editable`. */
	export let resourceType: 'chats' | 'notes' | 'tasks' = 'chats';
	/** A task's folder, whose tasks' tags the picker offers. */
	export let folderId: string | null = null;
	/** Show "+ Tag" without hovering a row, for places that aren't list rows. */
	export let alwaysShowAdd = false;
	/** Which edge the picker lines up with: end for list rows, start for a field. */
	export let align: 'start' | 'end' = 'start';
	/** With no tags, a plain "Tags" button like the composer's other fields, not the dashed chip. */
	export let labeled = false;
	export let editable: boolean | null = null;
	export let onChange: (tags: FolderTag[]) => Promise<void> | void = async () => {};

	let show = false;
	let assigned: FolderTag[] = [];
	$: assigned = chat.tags ?? [];
</script>

{#snippet pills()}
	{#each assigned.slice(0, max) as tag (tag.id)}
		<span
			class="inline-flex h-5 min-w-0 max-w-28 items-center gap-1.5 rounded-full border border-base-100/60 ps-2 pe-1.25 text-[0.6875rem] text-base-600 dark:border-base-800/60 dark:text-base-300"
			title={tag.name}
		>
			<span class="size-1.5 shrink-0 rounded-full {tagDot(tag)}"></span>
			<span class="truncate">{tag.name}</span>
		</span>
	{/each}
	{#if assigned.length > max}
		<span
			class="inline-flex h-5 shrink-0 items-center rounded-full border border-base-100/60 px-1.5 text-[0.6875rem] text-base-500 dark:border-base-800/60 dark:text-base-400"
			title={assigned
				.slice(max)
				.map((tag) => tag.name)
				.join(', ')}>+{assigned.length - max}</span
		>
	{/if}
{/snippet}

{#if editable ?? $canEdit?.(chat as WorkspaceChat)}
	<Dropdown role="dialog" ariaLabel={$i18n.t('Tags')} bind:show {align}>
		<button
			type="button"
			class="flex min-w-0 items-center gap-1 rounded-full"
			title={assigned.length ? undefined : $i18n.t('Add tags')}
		>
			{@render pills()}
			{#if !assigned.length && labeled}
				<span
					class="flex h-6 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md px-1 text-xs text-base-400 transition-colors hover:text-base-900 dark:text-base-500 dark:hover:text-base-0"
				>
					<TagIcon className="size-3.5" strokeWidth="1.75" />{$i18n.t('Tags')}
				</span>
			{:else if !assigned.length}
				<span
					class="tag-add flex h-5 shrink-0 items-center gap-1 whitespace-nowrap rounded-full border border-dashed border-base-200 px-1.5 text-[0.6875rem] text-base-400 transition-colors hover:border-base-300 hover:text-base-600 dark:border-base-700 dark:text-base-500 dark:hover:text-base-300"
					class:open={show || alwaysShowAdd}
				>
					<Plus className="size-2.5" strokeWidth="2" />{$i18n.t('Tag')}
				</span>
			{/if}
			<span class="sr-only">{$i18n.t('Edit tags for {{title}}', { title: chat.title })}</span>
		</button>

		<DropdownMenu slot="content" className="w-52 text-base-700 dark:text-base-200">
			<TagPicker
				{resourceType}
				{folderId}
				id={chat.id}
				{assigned}
				onChange={async (next) => {
					assigned = next;
					await onChange(next);
				}}
			/>
		</DropdownMenu>
	</Dropdown>
{:else if assigned.length}
	<div class="flex min-w-0 items-center gap-1">{@render pills()}</div>
{/if}

<style>
	@media (hover: hover) {
		.tag-add {
			opacity: 0;
		}
		.tag-add.open,
		:global([data-folder-item]:hover) .tag-add,
		:global([data-folder-item]:focus-within) .tag-add,
		:global([data-note-item]:hover) .tag-add,
		:global([data-note-item]:focus-within) .tag-add,
		:global([data-task-row]:hover) .tag-add,
		:global([data-task-row]:focus-within) .tag-add,
		:global([data-tags-shown]) .tag-add {
			opacity: 1;
		}
	}
</style>
