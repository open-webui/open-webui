<script lang="ts">
	import { getContext, onDestroy, onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { socket, user } from '$lib/stores';
	import { getPageContext } from '$lib/utils/page';
	import {
		getTaskTags,
		getTasks,
		updateTaskById,
		type Task,
		type TaskChanges
	} from '$lib/apis/tasks';
	import type { FolderTag } from '$lib/utils/tags';
	import { NO_PRIORITY, priorityDefs, type CustomStatus } from '$lib/utils/folders';
	import { categoryName, focusOrder, taskStatuses } from '$lib/utils/tasks';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import FilterMenu from '$lib/components/workspace/common/FilterMenu.svelte';
	import FileNavIcon from '$lib/components/chat/FileNav/Icon.svelte';
	import AdjustmentsHorizontal from '$lib/components/icons/AdjustmentsHorizontal.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import TaskBoard from './TaskBoard.svelte';
	import TaskList from './TaskList.svelte';
	import TaskModal from './TaskModal.svelte';
	import { groupTasks, statusForCategory, type TaskGroup, type TaskGrouping } from './groups';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const { goto } = getPageContext();

	// A folder's tasks, or the user's own across folders.
	export let folder: { id: string; name: string; icon?: string | null; statuses: unknown } | null =
		null;
	export let mine: 'assigned' | 'created' | null = null;
	export let canCreate = true;
	export let onManageStatuses: ((statuses: CustomStatus[]) => void) | null = null;

	type Display = {
		view: 'list' | 'board';
		grouping: TaskGrouping;
		sortBy: 'updated_at' | 'created_at' | 'priority' | 'due_date' | 'title';
		sortDir: 'asc' | 'desc';
		showEmpty: boolean;
	};
	const DISPLAY_KEY = 'task-display';
	const readDisplay = (): Display => {
		const fallback: Display = {
			view: 'list',
			grouping: 'status',
			sortBy: 'priority',
			sortDir: 'desc',
			showEmpty: false
		};
		try {
			return { ...fallback, ...JSON.parse(localStorage.getItem(DISPLAY_KEY) ?? '{}') };
		} catch {
			return fallback;
		}
	};
	let display = readDisplay();
	const saveDisplay = (value: Display) => {
		try {
			localStorage.setItem(DISPLAY_KEY, JSON.stringify(value));
		} catch {
			// Display options are only remembered when storage is available.
		}
	};
	$: saveDisplay(display);
	// The board needs columns; folder grouping only makes sense across folders.
	$: grouping =
		(display.grouping === 'folder' && folder) ||
		(display.view === 'board' && display.grouping === 'none')
			? 'status'
			: display.grouping;

	let query = '';
	let searchInput: HTMLInputElement;
	let filters = { status: '', priority: '', assignee: '', folder: '', tag: '' };
	// The tags on the tasks this view can show, for its tag filter.
	let tagOptions: FolderTag[] = [];
	const setFilter = (key: keyof typeof filters) => (value: string) =>
		(filters = { ...filters, [key]: value });

	let tasks: Task[] = [];
	let hasMore = false;
	let page = 1;
	let loading = false;
	let loaded = false;
	let request = 0;
	let showCreate = false;
	// Done and canceled start folded, as Linear's Focus does.
	let collapsed: Record<string, boolean> = {
		'category:done': true,
		'category:canceled': true
	};

	$: statuses = folder ? taskStatuses(folder.statuses, (key) => $i18n.t(key)) : null;

	const load = async (more = false) => {
		const id = ++request;
		loading = true;
		page = more ? page + 1 : 1;
		const status = filters.status;
		if (!more)
			getTaskTags(localStorage.token, folder?.id ?? null)
				.then((tags) => (tagOptions = tags))
				.catch(() => {});
		const result = await getTasks(localStorage.token, {
			folder_id: folder?.id,
			assigned_to_me: mine === 'assigned',
			created_by_me: mine === 'created',
			search: query.trim(),
			...(status ? (folder ? { status: [status] } : { category: [status] }) : {}),
			priority: filters.priority ? [filters.priority] : [],
			assignee_id: filters.assignee
				? [filters.assignee === 'me' ? ($user?.id ?? '') : filters.assignee]
				: [],
			folder: filters.folder ? [filters.folder] : [],
			tag: filters.tag ? [filters.tag] : [],
			sort_by: display.sortBy,
			sort_dir: display.sortDir,
			page
		}).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (id !== request) return;
		loading = false;
		loaded = true;
		if (!result) return;
		tasks = more
			? [...tasks, ...result.tasks.filter((t) => !tasks.some((o) => o.id === t.id))]
			: result.tasks;
		hasMore = result.has_more;
	};

	// Reload when the scope, filters or ordering change; typing waits a moment.
	let searchTimer: ReturnType<typeof setTimeout>;
	$: void (folder?.id, mine, filters, display.sortBy, display.sortDir, load());
	const search = () => {
		clearTimeout(searchTimer);
		searchTimer = setTimeout(() => load(), 250);
	};

	$: groups = groupTasks(tasks, grouping, {
		statuses,
		showEmpty: display.showEmpty,
		t: (key) => $i18n.t(key)
	});

	const inScope = (task: Task) =>
		folder
			? task.folder_id === folder.id
			: mine === 'assigned'
				? task.assignee_id === $user?.id
				: task.user_id === $user?.id;

	const replace = (next: Task) => {
		const index = tasks.findIndex((task) => task.id === next.id);
		const merged =
			index >= 0 && next.write_access == null
				? { ...next, write_access: tasks[index].write_access }
				: next;
		if (!inScope(merged)) tasks = tasks.filter((task) => task.id !== next.id);
		else if (index >= 0) tasks = tasks.map((task) => (task.id === next.id ? merged : task));
		else tasks = [merged, ...tasks];
	};

	const update = async (task: Task, changes: TaskChanges) => {
		replace({ ...task, ...changes });
		const next = await updateTaskById(localStorage.token, task.id, changes).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (next) replace(next);
		else void load();
	};

	const drop = (task: Task, group: TaskGroup) => {
		const set = group.set;
		if (!set) return;
		if (set.status) void update(task, { status: set.status });
		else if ('category' in set) {
			const status = statusForCategory(task, set.category ?? null, (key) => $i18n.t(key));
			if (status) void update(task, { status });
		} else if (set.priority)
			void update(task, { priority: set.priority === NO_PRIORITY ? null : set.priority });
		else if ('assignee' in set) {
			replace({ ...task, assignee: set.assignee ?? null });
			void update(task, { assignee_id: set.assignee?.id ?? null });
		}
	};

	const open = (task: Task) => goto(`/tasks/${task.id}`);

	// Another tab or person changed a task: keep the list current without reloading it.
	const onEvent = (event: { data?: { type?: string; data?: any } }) => {
		const type = event?.data?.type;
		if (type === 'task:changed') replace(event.data!.data.task);
		else if (type === 'task:deleted')
			tasks = tasks.filter((task) => task.id !== event.data!.data.id);
	};
	onMount(() => $socket?.on('events', onEvent));
	onDestroy(() => {
		$socket?.off('events', onEvent);
		clearTimeout(searchTimer);
	});

	// c writes a task and / searches while the list is on screen, unless you're typing or a dialog is open.
	let root: HTMLElement;
	const keys = (event: KeyboardEvent) => {
		if (
			event.defaultPrevented ||
			event.metaKey ||
			event.ctrlKey ||
			event.altKey ||
			event.isComposing
		)
			return;
		if (!root?.offsetParent || document.querySelector('[aria-modal="true"]')) return;
		const target = event.target as HTMLElement;
		if (target.closest('input, textarea, select, [contenteditable="true"], [role="menu"]')) return;
		if (event.key === 'c' && canCreate) {
			event.preventDefault();
			showCreate = true;
		} else if (event.key === '/') {
			event.preventDefault();
			searchInput?.focus();
		}
	};

	$: statusItems = statuses
		? statuses.map((item) => ({ value: item.id, label: item.name }))
		: focusOrder.map((glyph) => ({
				value: glyph ?? 'none',
				label: categoryName(glyph, (key) => $i18n.t(key))
			}));
	$: folderItems = [
		...new Map(
			tasks.filter((task) => task.folder).map((task) => [task.folder_id, task.folder!.name])
		)
	].map(([value, label]) => ({ value, label }));
	$: groupings = [
		['none', $i18n.t('No grouping')],
		['status', $i18n.t('Status')],
		['priority', $i18n.t('Priority')],
		['assignee', $i18n.t('Assignee')],
		...(folder ? [] : [['folder', $i18n.t('Folder')]])
	] as [TaskGrouping, string][];
	$: orderings = [
		['priority', $i18n.t('Priority')],
		['updated_at', $i18n.t('Updated')],
		['created_at', $i18n.t('Created')],
		['due_date', $i18n.t('Due date')],
		['title', $i18n.t('Title')]
	] as [Display['sortBy'], string][];

	const iconButton =
		'relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0';
	const subTrigger =
		'flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 rounded-xl px-2 text-left text-[0.8125rem] outline-hidden select-none';
</script>

<svelte:window on:keydown={keys} />

<div bind:this={root} class="flex h-full min-h-0 flex-col">
	<div class="flex h-8 shrink-0 items-center gap-1 px-3 pb-1">
		<label
			class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
		>
			<FileNavIcon name="search" size={14} class="shrink-0" />
			<input
				class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
				bind:this={searchInput}
				bind:value={query}
				on:input={search}
				on:keydown={(event) => {
					if (event.isComposing || event.key !== 'Escape') return;
					if (query) {
						query = '';
						search();
					} else searchInput.blur();
				}}
				aria-label={$i18n.t('Search Tasks')}
				placeholder={$i18n.t('Search Tasks')}
			/>
			{#if query}
				<button
					type="button"
					class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
					aria-label={$i18n.t('Clear search')}
					on:click={() => {
						query = '';
						search();
					}}
				>
					<XMark className="size-3" strokeWidth="2" />
				</button>
			{/if}
		</label>

		<div class="flex shrink-0 items-center gap-1">
			<FilterMenu
				sections={[
					{
						label: $i18n.t('Status'),
						value: filters.status,
						items: statusItems,
						onChange: setFilter('status')
					},
					{
						label: $i18n.t('Priority'),
						value: filters.priority,
						items: priorityDefs((key) => $i18n.t(key)).map((item) => ({
							value: item.id,
							label: item.name
						})),
						onChange: setFilter('priority')
					},
					...(mine === 'assigned'
						? []
						: [
								{
									label: $i18n.t('Assignee'),
									value: filters.assignee,
									items: [
										{ value: 'me', label: $i18n.t('Me') },
										{ value: 'none', label: $i18n.t('Unassigned') }
									],
									onChange: setFilter('assignee')
								}
							]),
					...(tagOptions.length || filters.tag
						? [
								{
									label: $i18n.t('Tag'),
									value: filters.tag,
									items: [
										...tagOptions.map((tag) => ({ value: tag.id, label: tag.name })),
										{ value: 'none', label: $i18n.t('Untagged') }
									],
									onChange: setFilter('tag')
								}
							]
						: []),
					...(folder || !folderItems.length
						? []
						: [
								{
									label: $i18n.t('Folder'),
									value: filters.folder,
									items: folderItems,
									onChange: setFilter('folder')
								}
							])
				]}
			/>

			<Dropdown align="end">
				<button
					type="button"
					class={iconButton}
					aria-label={$i18n.t('Display options')}
					title={$i18n.t('Display options')}
				>
					<AdjustmentsHorizontal className="size-3.75" />
				</button>
				<DropdownMenu slot="content" className="w-52">
					{#each [['list', $i18n.t('List')], ['board', $i18n.t('Board')]] as const as [value, label]}
						<button
							type="button"
							role="menuitemradio"
							aria-checked={display.view === value}
							on:click={() => (display = { ...display, view: value })}
						>
							<span class="flex-1 text-left">{label}</span>
							{#if display.view === value}<Check className="size-3! shrink-0" />{/if}
						</button>
					{/each}
					<hr class="border-base-50/30 dark:border-base-800/30" />
					<DropdownSub contentClass="select-none z-50" maxWidth={320} sideOffset={6}>
						<button slot="trigger" type="button" class={subTrigger}>
							<span class="min-w-0 flex-1 truncate text-left"
								>{display.view === 'board' ? $i18n.t('Columns') : $i18n.t('Grouping')}</span
							>
							<span class="truncate text-base-500 dark:text-base-400"
								>{groupings.find(([value]) => value === grouping)?.[1]}</span
							>
							<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
						</button>
						{#each groupings.filter(([value]) => display.view === 'list' || value !== 'none') as [value, label]}
							<button
								type="button"
								role="menuitemradio"
								aria-checked={grouping === value}
								on:click={() => (display = { ...display, grouping: value })}
							>
								<span class="flex-1 text-left">{label}</span>
								{#if grouping === value}<Check className="size-3! shrink-0" />{/if}
							</button>
						{/each}
					</DropdownSub>
					<DropdownSub contentClass="select-none z-50" maxWidth={320} sideOffset={6}>
						<button slot="trigger" type="button" class={subTrigger}>
							<span class="min-w-0 flex-1 truncate text-left">{$i18n.t('Ordering')}</span>
							<span class="truncate text-base-500 dark:text-base-400"
								>{orderings.find(([value]) => value === display.sortBy)?.[1]}</span
							>
							<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
						</button>
						{#each orderings as [value, label]}
							<button
								type="button"
								role="menuitemradio"
								aria-checked={display.sortBy === value}
								on:click={() =>
									(display = {
										...display,
										sortBy: value,
										sortDir: value === 'title' || value === 'due_date' ? 'asc' : 'desc'
									})}
							>
								<span class="flex-1 text-left">{label}</span>
								{#if display.sortBy === value}<Check className="size-3! shrink-0" />{/if}
							</button>
						{/each}
						<hr class="border-base-50/30 dark:border-base-800/30" />
						{#each [['asc', $i18n.t('Ascending')], ['desc', $i18n.t('Descending')]] as const as [value, label]}
							<button
								type="button"
								role="menuitemradio"
								aria-checked={display.sortDir === value}
								on:click={() => (display = { ...display, sortDir: value })}
							>
								<span class="flex-1 text-left">{label}</span>
								{#if display.sortDir === value}<Check className="size-3! shrink-0" />{/if}
							</button>
						{/each}
					</DropdownSub>
					<hr class="border-base-50/30 dark:border-base-800/30" />
					<button
						type="button"
						role="menuitemcheckbox"
						aria-checked={display.showEmpty}
						on:click={() => (display = { ...display, showEmpty: !display.showEmpty })}
					>
						<span class="flex-1 text-left">{$i18n.t('Show empty groups')}</span>
						{#if display.showEmpty}<Check className="size-3! shrink-0" />{/if}
					</button>
				</DropdownMenu>
			</Dropdown>

			{#if canCreate}
				<button
					type="button"
					class={iconButton}
					aria-label={$i18n.t('New task')}
					title={$i18n.t('New task')}
					on:click={() => (showCreate = true)}
				>
					<Plus className="size-3.5" strokeWidth="2" />
				</button>
			{/if}
		</div>
	</div>

	<div class="min-h-0 flex-1">
		{#if !loaded}
			<div class="flex h-full items-center justify-center"><Spinner className="size-4" /></div>
		{:else if !tasks.length && !loading}
			<div class="flex h-full flex-col items-center justify-center gap-1 px-6 pb-16 text-center">
				<div class="text-sm text-base-800 dark:text-base-100">
					{query || Object.values(filters).some(Boolean)
						? $i18n.t('No tasks found')
						: $i18n.t('No tasks yet')}
				</div>
				{#if !query && !Object.values(filters).some(Boolean)}
					<div class="text-xs text-base-500 dark:text-base-400">
						{folder
							? $i18n.t('Tasks in this folder will show up here.')
							: mine === 'assigned'
								? $i18n.t('Tasks assigned to you will show up here.')
								: $i18n.t('Tasks you create will show up here.')}
					</div>
					{#if canCreate}
						<button
							type="button"
							class="mt-2 text-xs text-base-400 transition-colors hover:text-base-600 dark:text-base-500 dark:hover:text-base-300"
							on:click={() => (showCreate = true)}>{$i18n.t('New task')}</button
						>
					{/if}
				{/if}
			</div>
		{:else if display.view === 'board'}
			<TaskBoard
				{groups}
				inFolder={!!folder}
				{loading}
				{hasMore}
				onOpen={open}
				onDrop={drop}
				onMore={() => load(true)}
			/>
		{:else}
			<TaskList
				{groups}
				inFolder={!!folder}
				{collapsed}
				{loading}
				{hasMore}
				onCollapse={(id) => (collapsed = { ...collapsed, [id]: !collapsed[id] })}
				onUpdate={(task, changes) => void update(task, changes)}
				onOpen={open}
				onMore={() => load(true)}
				onManageStatuses={onManageStatuses ? (_, list) => onManageStatuses?.(list) : null}
			/>
		{/if}
	</div>
</div>

<TaskModal
	bind:show={showCreate}
	folder={folder ? { id: folder.id, name: folder.name, icon: folder.icon } : null}
	onCreated={(task) => {
		if (inScope(task)) replace(task);
	}}
/>
