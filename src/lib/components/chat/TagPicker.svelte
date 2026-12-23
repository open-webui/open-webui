<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { mobile, tags as userTags } from '$lib/stores';
	import {
		addTagById,
		deleteTagById,
		getAllTags,
		getTagsById,
		updateTagColorById
	} from '$lib/apis/chats';
	import {
		addNoteTagById,
		deleteNoteTagById,
		getNoteTagsById,
		updateNoteTagColorById
	} from '$lib/apis/notes';
	import {
		addTaskTagById,
		deleteTaskTagById,
		getTaskTags,
		getTaskTagsById,
		updateTaskTagColorById
	} from '$lib/apis/tasks';
	import { colorDot, tagColor, tagColors, tagDot, type FolderTag } from '$lib/utils/tags';
	import Check from '$lib/components/icons/Check.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	/** Search, toggle, create and recolor a chat's, note's or task's tags. Render it inside a menu. */
	export let resourceType: 'chats' | 'notes' | 'tasks' = 'chats';
	/** Empty for a task not created yet: the picker then only edits `assigned`. */
	export let id: string;
	/** A task's folder: its tasks' tags are the ones offered, since they're the folder owner's. */
	export let folderId: string | null = null;
	/** The current tags; null fetches them when the picker opens. */
	export let assigned: FolderTag[] | null = null;

	const loaders = { chats: getTagsById, notes: getNoteTagsById, tasks: getTaskTagsById };
	const adders = { chats: addTagById, notes: addNoteTagById, tasks: addTaskTagById };
	const removers = { chats: deleteTagById, notes: deleteNoteTagById, tasks: deleteTaskTagById };
	const colorers = {
		chats: updateTagColorById,
		notes: updateNoteTagColorById,
		tasks: updateTaskTagColorById
	};
	export let onChange: (assigned: FolderTag[]) => Promise<void> | void = () => {};

	let query = '';
	// The tag whose color row is open.
	let coloring = '';
	let busy = false;
	let input: HTMLInputElement;

	let folderTags: FolderTag[] = [];

	$: current = assigned ?? [];
	$: known = resourceType === 'tasks' ? folderTags : (($userTags ?? []) as FolderTag[]);
	$: needle = query.trim().toLowerCase();
	$: options = [
		...current,
		...known.filter((tag) => !current.some((item) => item.id === tag.id))
	].filter((tag) => tag.name.toLowerCase().includes(needle));
	$: canCreate =
		needle &&
		needle !== 'none' &&
		![...current, ...known].some(
			(tag) => tag.id === needle.replaceAll(' ', '_') || tag.name.toLowerCase() === needle
		);

	const isAssigned = (tag: FolderTag) => current.some((item) => item.id === tag.id);

	const refresh = async () => {
		if (resourceType === 'tasks') folderTags = await getTaskTags(getAccessToken(), folderId);
		else $userTags = await getAllTags(getAccessToken());
	};

	const add = (name: string): Promise<FolderTag[]> =>
		id
			? adders[resourceType](getAccessToken(), id, name)
			: Promise.resolve([...current, { id: name.toLowerCase().replaceAll(' ', '_'), name }]);
	const remove = (tag: FolderTag): Promise<FolderTag[]> =>
		id
			? removers[resourceType](getAccessToken(), id, tag.name)
			: Promise.resolve(current.filter((item) => item.id !== tag.id));

	async function mutate(action: () => Promise<FolderTag[]>, reset = false) {
		if (busy) return;
		busy = true;
		try {
			assigned = await action();
			if (reset) query = '';
			await refresh();
			await onChange(assigned);
		} catch (error) {
			toast.error(String(error));
		} finally {
			busy = false;
			await tick();
			if (!$mobile) input?.focus();
		}
	}

	const toggle = (tag: FolderTag) => mutate(() => (isAssigned(tag) ? remove(tag) : add(tag.name)));

	onMount(async () => {
		if (!$mobile) input?.focus();
		try {
			const [, mine] = await Promise.all([
				refresh(),
				assigned || !id ? Promise.resolve(assigned) : loaders[resourceType](getAccessToken(), id)
			]);
			assigned = mine ?? [];
		} catch (error) {
			toast.error(String(error));
		}
	});
</script>

<form
	on:submit|preventDefault={() => {
		const exact = options.find((tag) => tag.name.toLowerCase() === needle);
		if (exact) void toggle(exact);
		else if (canCreate) void mutate(() => add(query.trim()), true);
	}}
>
	<input
		bind:this={input}
		class="h-7 w-full bg-transparent px-2 text-xs outline-none placeholder:text-base-400 dark:placeholder:text-base-500"
		aria-label={$i18n.t('Find or create a tag')}
		placeholder={$i18n.t('Add tags…')}
		maxlength="64"
		bind:value={query}
		disabled={busy}
	/>
</form>

<div
	class="max-h-56 overflow-y-auto pt-0.5"
	role={options.length || canCreate ? 'menu' : 'group'}
	aria-label={$i18n.t('Tags')}
>
	{#each options as tag (tag.id)}
		{@const checked = isAssigned(tag)}
		<div
			class="group/tag flex h-[1.6875rem] items-center rounded-xl pe-1 hover:bg-base-50/60 dark:hover:bg-base-800/60"
		>
			<button
				type="button"
				role="menuitemcheckbox"
				aria-checked={checked}
				class="flex h-full min-w-0 flex-1 items-center gap-2 px-2 text-[0.8125rem]"
				disabled={busy}
				on:click={() => toggle(tag)}
			>
				<span
					class="me-1 flex size-3 shrink-0 items-center justify-center rounded-[0.25rem] border transition-colors {checked
						? 'border-base-800 bg-base-800 text-base-0 dark:border-base-100 dark:bg-base-100 dark:text-base-900'
						: 'border-base-300 dark:border-base-600'}"
				>
					{#if checked}<Check className="size-2" strokeWidth="3.5" />{/if}
				</span>
				<span class="size-1.5 shrink-0 rounded-full {tagDot(tag)}"></span>
				<span class="min-w-0 flex-1 truncate text-start">{tag.name}</span>
			</button>
			{#if checked && id}
				<button
					type="button"
					class="flex size-5 items-center justify-center rounded-md transition hover:bg-base-100 focus-visible:opacity-100 group-hover/tag:opacity-100 dark:hover:bg-base-800 {coloring ===
					tag.id
						? 'opacity-100'
						: 'opacity-0'}"
					aria-label={$i18n.t('Color for {{tag}}', { tag: tag.name })}
					aria-expanded={coloring === tag.id}
					title={$i18n.t('Applies wherever you use this tag')}
					disabled={busy}
					on:click={() => (coloring = coloring === tag.id ? '' : tag.id)}
				>
					<span class="size-2 rounded-full ring-2 ring-base-0 dark:ring-base-850 {tagDot(tag)}"
					></span>
				</button>
			{/if}
		</div>
		<!-- Colors open inline, so the picker also works inside hover submenus. -->
		{#if checked && coloring === tag.id}
			<div
				class="flex items-center gap-0.5 pb-1 ps-6"
				role="group"
				aria-label={$i18n.t('Color for {{tag}}', { tag: tag.name })}
			>
				{#each tagColors as color}
					<button
						type="button"
						role="menuitemradio"
						aria-checked={tagColor(tag) === color}
						aria-label={$i18n.t(color)}
						title={$i18n.t(color)}
						class="flex size-5 items-center justify-center rounded-md hover:bg-base-50 dark:hover:bg-base-800"
						disabled={busy}
						on:click={() =>
							mutate(() => colorers[resourceType](getAccessToken(), id, tag.name, color))}
					>
						<span
							class="size-2 rounded-full {colorDot(color)} {tagColor(tag) === color
								? 'ring-2 ring-base-300 ring-offset-1 ring-offset-base-0 dark:ring-base-600 dark:ring-offset-base-850'
								: ''}"
						></span>
					</button>
				{/each}
			</div>
		{/if}
	{/each}

	{#if canCreate}
		<button
			type="button"
			class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] hover:bg-base-50/60 dark:hover:bg-base-800/60"
			disabled={busy}
			on:click={() => mutate(() => add(query.trim()), true)}
		>
			<Plus className="size-3 text-base-400" />
			<span class="min-w-0 truncate">{$i18n.t('Create “{{name}}”', { name: query.trim() })}</span>
		</button>
	{:else if !options.length}
		<div class="px-2 py-1.5 text-xs text-base-400 dark:text-base-500">
			{$i18n.t('No tags yet. Type to create one.')}
		</div>
	{/if}
</div>
