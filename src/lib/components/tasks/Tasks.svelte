<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onDestroy, onMount, tick } from 'svelte';
	import { toast } from 'svelte-sonner';
	import { settings, socket, user } from '$lib/stores';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { focusIfLost } from '$lib/utils/listFocus';
	import { getPageContext } from '$lib/utils/page';
	import type { AppLayoutContext } from '$lib/types';
	import {
		getTaskAssignees,
		getTaskTags,
		getTasks,
		updateTaskById,
		type Task,
		type TaskChanges,
		type TaskPerson
	} from '$lib/apis/tasks';
	import { tagDot, type FolderTag } from '$lib/utils/tags';
	import {
		NO_PRIORITY,
		priorityDefs,
		type CustomStatus,
		type FolderPriority
	} from '$lib/utils/folders';
	import { categoryColor, categoryName, focusOrder, taskStatuses } from '$lib/utils/tasks';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import StatusIcon from '$lib/components/chat/Placeholder/FolderStatusIcon.svelte';
	import PriorityIcon from '$lib/components/chat/Placeholder/FolderPriorityIcon.svelte';
	import AdjustmentsHorizontal from '$lib/components/icons/AdjustmentsHorizontal.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import TagIcon from '$lib/components/icons/Tag.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import TaskBoard from './TaskBoard.svelte';
	import TaskList from './TaskList.svelte';
	import TaskModal from './TaskModal.svelte';
	import {
		UNTAGGED,
		groupTasks,
		statusForCategory,
		type TaskGroup,
		type TaskGrouping
	} from './groups';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const { goto } = getPageContext();
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

	// A folder's tasks, or the user's own across folders.
	export let folder: { id: string; name: string; icon?: string | null; statuses: unknown } | null =
		null;
	export let mine: 'assigned' | 'created' | null = null;
	export let canCreate = true;
	export let onManageStatuses: ((statuses: CustomStatus[]) => void) | null = null;
	/** Saves the folder's statuses in a new order, as status ids; the board's column headers drag. */
	export let onReorderStatuses: ((ids: string[]) => Promise<void>) | null = null;

	const t = (key: string) => $i18n.t(key);

	type SortKey = 'updated_at' | 'created_at' | 'priority' | 'due_date' | 'title';
	// The filter and display menus follow the folder chat list's; Users is Assignee here, and
	// Activity (generating, unread) has no task counterpart.
	type Facet = 'status' | 'priority' | 'tags' | 'assignee' | 'folder' | 'updated';

	const updatedOptions = [
		['today', 'Today'],
		['7d', 'Last 7 days'],
		['30d', 'Last 30 days']
	] as const;

	// Layout and ordering are personal preferences; filters stay per visit.
	const PREFS = 'task-display';
	const prefs = (() => {
		try {
			return JSON.parse(localStorage.getItem(PREFS) ?? '{}') ?? {};
		} catch {
			return {};
		}
	})();
	const groupingPref = (value: unknown, fallback: TaskGrouping): TaskGrouping =>
		value === 'none' ||
		value === 'status' ||
		value === 'priority' ||
		value === 'tags' ||
		value === 'assignee' ||
		value === 'folder'
			? value
			: fallback;
	let view: 'list' | 'board' = prefs.view === 'board' ? 'board' : 'list';
	// List grouping, board columns and board rows (swimlanes) are separate choices.
	let grouping: TaskGrouping = groupingPref(prefs.grouping, 'status');
	let columnsBy = groupingPref(prefs.columnsBy, 'status');
	if (columnsBy === 'none') columnsBy = 'status';
	let rowsBy: TaskGrouping =
		groupingPref(prefs.rowsBy, 'none') === columnsBy ? 'none' : groupingPref(prefs.rowsBy, 'none');
	let sortBy: SortKey = (
		['updated_at', 'created_at', 'priority', 'due_date', 'title'] as SortKey[]
	).includes(prefs.sortBy)
		? prefs.sortBy
		: 'priority';
	let sortDir: 'asc' | 'desc' =
		prefs.sortDir === 'asc' || prefs.sortDir === 'desc'
			? prefs.sortDir
			: sortBy === 'title' || sortBy === 'due_date'
				? 'asc'
				: 'desc';
	let showEmptyGroups = prefs.showEmptyGroups === true;
	let showPriority = prefs.showPriority !== false;
	const savePrefs = () => {
		try {
			localStorage.setItem(
				PREFS,
				JSON.stringify({
					view,
					grouping,
					columnsBy,
					rowsBy,
					sortBy,
					sortDir,
					showEmptyGroups,
					showPriority
				})
			);
		} catch {
			/* Storage is optional. */
		}
	};

	// Folder groups only make sense across folders.
	const scoped = (by: TaskGrouping): TaskGrouping => (by === 'folder' && folder ? 'status' : by);
	$: listBy = scoped(grouping);
	$: columnBy = scoped(columnsBy);
	$: rowBy = scoped(rowsBy) === columnBy ? 'none' : scoped(rowsBy);

	let query = '';
	let searchInput: HTMLInputElement;
	let statusFilter: string[] = [];
	let priorityFilter: string[] = [];
	let tagFilter: string[] = [];
	let assigneeFilter: string[] = [];
	let folderFilter: string[] = [];
	let updatedRange = '';
	let updatedAtGte: number | undefined = undefined;

	// The options the filter offers: this view's tags, the people tasks can go to, the folders seen.
	let tagOptions: FolderTag[] = [];
	// $i18n.t('Me')
	let assigneeOptions: TaskPerson[] = [];
	let knownFolders = new Map<string, string>();

	let filterShow = false;
	let filterDropdown: Dropdown;
	let filterButton: HTMLButtonElement;
	let filterQuery = '';

	let tasks: Task[] = [];
	let hasMore = false;
	let page = 1;
	let loading = false;
	let loaded = false;
	let request = 0;
	let showCreate = false;
	// Folded groups are remembered per folder (or Tasks page tab) and grouping, as in folder chat lists.
	const COLLAPSED = 'task-collapsed';
	let folded: Record<string, Record<string, boolean>> = (() => {
		try {
			return JSON.parse(localStorage.getItem(COLLAPSED) ?? '{}') ?? {};
		} catch {
			return {};
		}
	})();
	// Done and canceled start folded, as Linear's Focus does, until someone unfolds them.
	const startFolded: Record<string, boolean> = { 'category:done': true, 'category:canceled': true };
	$: scope = folder?.id ?? mine ?? 'all';
	$: listKey = `${scope}:${listBy}`;
	$: rowsKey = `${scope}:rows:${rowBy}`;
	$: collapsed = { ...startFolded, ...(folded[listKey] ?? {}) };
	$: collapsedRows = { ...startFolded, ...(folded[rowsKey] ?? {}) };
	$: columnsKey = `${scope}:columns:${columnBy}`;
	$: collapsedColumns = folded[columnsKey] ?? {};
	const toggleFolded = (key: string, id: string, isFolded: boolean) => {
		folded = { ...folded, [key]: { ...(folded[key] ?? {}), [id]: !isFolded } };
		try {
			localStorage.setItem(COLLAPSED, JSON.stringify(folded));
		} catch {
			/* Storage is optional. */
		}
	};

	$: statuses = folder ? taskStatuses(folder.statuses, t) : null;

	const load = async (more = false) => {
		const id = ++request;
		loading = true;
		page = more ? page + 1 : 1;
		if (!more) {
			getTaskTags(getAccessToken(), folder?.id ?? null)
				.then((tags) => (tagOptions = tags))
				.catch(() => {});
			if (folder)
				getTaskAssignees(getAccessToken(), folder.id)
					.then((people) => (assigneeOptions = people))
					.catch(() => {});
		}
		const result = await getTasks(getAccessToken(), {
			folder_id: folder?.id,
			assigned_to_me: mine === 'assigned',
			created_by_me: mine === 'created',
			search: query.trim(),
			// In a folder statuses are its own; across folders they're categories.
			...(statusFilter.length
				? folder
					? { status: statusFilter }
					: { category: statusFilter }
				: {}),
			priority: priorityFilter,
			assignee_id: assigneeFilter,
			tag: tagFilter,
			folder: folderFilter,
			updated_at_gte: updatedAtGte,
			sort_by: sortBy,
			sort_dir: sortDir,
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
		for (const task of result.tasks)
			if (task.folder) knownFolders.set(task.folder_id, task.folder.name);
		knownFolders = knownFolders;
		const people = new Map(assigneeOptions.map((person) => [person.id, person]));
		for (const task of result.tasks) if (task.assignee) people.set(task.assignee.id, task.assignee);
		assigneeOptions = [...people.values()].sort((a, b) => a.name.localeCompare(b.name));
	};

	// Reload when the scope changes; filters, ordering and search reload through `apply`.
	let searchTimer: ReturnType<typeof setTimeout>;
	$: void (folder?.id, mine, load());
	const apply = () => {
		clearTimeout(searchTimer);
		void load();
	};
	const search = () => {
		clearTimeout(searchTimer);
		searchTimer = setTimeout(apply, 250);
	};

	// The groups a view splits into, keeping only those a status or priority filter picked.
	const picked = (group: TaskGroup) =>
		group.status
			? !statusFilter.length || statusFilter.includes(group.status.id)
			: group.priority
				? !priorityFilter.length || priorityFilter.includes(group.priority)
				: true;
	const groupsBy = (by: TaskGrouping, showEmpty: boolean, _deps?: unknown) =>
		groupTasks(tasks, by, { statuses, showEmpty, t }).filter(picked);
	$: deps = [tasks, statuses, statusFilter, priorityFilter, $i18n];
	$: listGroups = groupsBy(listBy, showEmptyGroups, deps);
	$: boardColumns = groupsBy(columnBy, true, deps);
	$: boardRows = rowBy === 'none' ? null : groupsBy(rowBy, false, deps);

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

	const update = async (task: Task, changes: TaskChanges, preview: Partial<Task> = {}) => {
		replace({ ...task, ...changes, ...preview });
		const next = await updateTaskById(getAccessToken(), task.id, changes).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (next) replace(next);
		else void load();
	};

	// A drop sets what its column, and its row on a board with rows, stand for.
	const drop = (task: Task, sets: TaskGroup['set'][]) => {
		const changes: TaskChanges = {};
		const preview: Partial<Task> = {};
		for (const set of sets) {
			if (!set) continue;
			if (set.status) changes.status = set.status;
			else if ('category' in set) {
				const status = statusForCategory(task, set.category ?? null, t);
				if (status) changes.status = status;
			} else if (set.priority)
				changes.priority = set.priority === NO_PRIORITY ? null : set.priority;
			else if ('assignee' in set) {
				changes.assignee_id = set.assignee?.id ?? null;
				preview.assignee = set.assignee ?? null;
			}
		}
		const changed = Object.entries(changes).filter(
			([key, value]) => task[key as keyof Task] !== value
		);
		if (changed.length) void update(task, Object.fromEntries(changed), preview);
	};

	const open = (task: Task) =>
		appLayout?.openPageTab
			? appLayout.openPageTab({ href: `/tasks/${task.id}`, label: task.title })
			: goto(`/tasks/${task.id}`);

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

	function setView(next: 'list' | 'board') {
		if (view === next) return;
		view = next;
		savePrefs();
	}
	function setGrouping(next: TaskGrouping) {
		grouping = next;
		savePrefs();
	}
	function setColumns(next: TaskGrouping) {
		if (next === 'none') return;
		columnsBy = next;
		if (rowsBy === next) rowsBy = 'none';
		savePrefs();
	}
	function setRows(next: TaskGrouping) {
		if (next === columnsBy) return;
		rowsBy = next;
		savePrefs();
	}
	function setSort(key: SortKey, dir?: 'asc' | 'desc') {
		const nextDir =
			dir ?? (key === sortBy ? sortDir : key === 'title' || key === 'due_date' ? 'asc' : 'desc');
		if (key === sortBy && nextDir === sortDir) return;
		sortBy = key;
		sortDir = nextDir;
		savePrefs();
		apply();
	}

	// Filters: several values per facet, as in folder chat lists.
	const facets: { id: Facet; label: string }[] = [
		{ id: 'status', label: 'Status' },
		{ id: 'priority', label: 'Priority' },
		{ id: 'tags', label: 'Tags' },
		{ id: 'assignee', label: 'Assignee' },
		{ id: 'folder', label: 'Folder' },
		{ id: 'updated', label: 'Updated' }
	];
	$: shownFacets = facets.filter(
		(item) => (item.id !== 'assignee' || mine !== 'assigned') && (item.id !== 'folder' || !folder)
	);

	type FilterOption = {
		facet: Facet;
		value: string;
		label: string;
		checked: boolean;
		status?: CustomStatus;
		priority?: FolderPriority;
		dot?: string;
		avatar?: string;
		count?: number;
	};
	let filterOptions: FilterOption[] = [];
	$: filterOptions = [
		...(
			statuses ??
			focusOrder.map((glyph) => ({
				id: glyph ?? 'none',
				name: categoryName(glyph, t),
				glyph: glyph ?? undefined,
				color: categoryColor(glyph)
			}))
		).map((status) => ({
			facet: 'status' as Facet,
			value: status.id,
			label: status.name,
			checked: statusFilter.includes(status.id),
			status
		})),
		...priorityDefs(t).map((priority) => ({
			facet: 'priority' as Facet,
			value: priority.id as string,
			label: priority.name,
			checked: priorityFilter.includes(priority.id),
			priority: priority.id
		})),
		{
			facet: 'tags' as Facet,
			value: UNTAGGED,
			label: $i18n.t('Untagged'),
			checked: tagFilter.includes(UNTAGGED),
			dot: 'border border-dashed border-base-400 dark:border-base-500'
		},
		...tagOptions.map((tag) => ({
			facet: 'tags' as Facet,
			value: tag.id,
			label: tag.name,
			checked: tagFilter.includes(tag.id),
			dot: tagDot(tag),
			count: tag.count
		})),
		{
			facet: 'assignee' as Facet,
			value: 'none',
			label: $i18n.t('Unassigned'),
			checked: assigneeFilter.includes('none'),
			dot: 'border border-dashed border-base-400 dark:border-base-500'
		},
		...[...assigneeOptions]
			.sort((a, b) => a.name.localeCompare(b.name))
			.map((person) => ({
				facet: 'assignee' as Facet,
				value: person.id,
				label: person.archived_at ? `${person.name} (${$i18n.t('Archived')})` : person.name,
				checked: assigneeFilter.includes(person.id),
				avatar: `${WEBUI_API_BASE_URL}/users/${person.id}/profile/image`
			})),
		...[...knownFolders]
			.sort(([, a], [, b]) => a.localeCompare(b))
			.map(([id, name]) => ({
				facet: 'folder' as Facet,
				value: id,
				label: name,
				checked: folderFilter.includes(id)
			})),
		...updatedOptions.map(([value, label]) => ({
			facet: 'updated' as Facet,
			value: value as string,
			label: $i18n.t(label),
			checked: updatedRange === value
		}))
	];
	$: facetOptions = (id: Facet, search = '') =>
		filterOptions.filter(
			(option) =>
				option.facet === id && option.label.toLowerCase().includes(search.trim().toLowerCase())
		);
	const facetValues = (id: Facet) =>
		id === 'status'
			? statusFilter
			: id === 'priority'
				? priorityFilter
				: id === 'tags'
					? tagFilter
					: id === 'assignee'
						? assigneeFilter
						: id === 'folder'
							? folderFilter
							: updatedRange
								? [updatedRange]
								: [];
	// `_deps` only lets the template re-run it when the filters change.
	const facetCount = (id: Facet, _deps?: unknown) => facetValues(id).length;
	$: filterCount = [
		statusFilter,
		priorityFilter,
		tagFilter,
		assigneeFilter,
		folderFilter,
		updatedRange ? [updatedRange] : []
	].filter((values) => values.length).length;
	const toggled = (values: string[], value: string) =>
		values.includes(value) ? values.filter((item) => item !== value) : [...values, value];

	function selectUpdated(value: string) {
		updatedRange = updatedRange === value ? '' : value;
		const now = new Date();
		updatedAtGte = !updatedRange
			? undefined
			: Math.floor(
					(updatedRange === 'today'
						? new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
						: now.getTime() - (updatedRange === '7d' ? 7 : 30) * 86400000) / 1000
				);
	}

	function toggleOption(option: FilterOption) {
		if (option.facet === 'status') statusFilter = toggled(statusFilter, option.value);
		else if (option.facet === 'priority') priorityFilter = toggled(priorityFilter, option.value);
		else if (option.facet === 'tags') tagFilter = toggled(tagFilter, option.value);
		else if (option.facet === 'assignee') assigneeFilter = toggled(assigneeFilter, option.value);
		else if (option.facet === 'folder') folderFilter = toggled(folderFilter, option.value);
		else selectUpdated(option.value);
		apply();
	}

	function clearFacet(id: Facet) {
		if (id === 'status') statusFilter = [];
		else if (id === 'priority') priorityFilter = [];
		else if (id === 'tags') tagFilter = [];
		else if (id === 'assignee') assigneeFilter = [];
		else if (id === 'folder') folderFilter = [];
		else selectUpdated(updatedRange);
		apply();
		tick().then(() => focusIfLost(filterButton));
	}

	function clear() {
		query = '';
		statusFilter = [];
		priorityFilter = [];
		tagFilter = [];
		assigneeFilter = [];
		folderFilter = [];
		updatedRange = '';
		updatedAtGte = undefined;
		apply();
		tick().then(() => focusIfLost(filterButton));
	}

	function openFilter() {
		filterQuery = '';
		filterShow = true;
	}

	// c writes a task, / searches and f filters while the list is on screen, unless you're typing or a dialog is open.
	let root: HTMLElement;
	const keys = (event: KeyboardEvent) => {
		if ($settings?.keyboardShortcuts === false) return;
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
		if (
			target.closest(
				'input, textarea, select, [contenteditable="true"], [role="menu"], [role="dialog"]'
			)
		)
			return;
		if (event.key === 'c' && canCreate) {
			event.preventDefault();
			showCreate = true;
		} else if (event.key === '/') {
			event.preventDefault();
			searchInput?.focus();
		} else if (event.key === 'f') {
			event.preventDefault();
			filterQuery = '';
			if (filterDropdown) filterDropdown.openWithFocus();
			else filterShow = true;
		}
	};

	$: groupByLabel = (value: TaskGrouping) =>
		value === 'status'
			? $i18n.t('Status')
			: value === 'priority'
				? $i18n.t('Priority')
				: value === 'tags'
					? $i18n.t('Tags')
					: value === 'assignee'
						? $i18n.t('Assignee')
						: value === 'folder'
							? $i18n.t('Folder')
							: $i18n.t('None');
	// $i18n.t('No grouping')
	$: groupChoices = (
		['none', 'status', 'priority', 'tags', 'assignee', 'folder'] as TaskGrouping[]
	).filter((value) => value !== 'folder' || !folder);
	const orderings = [
		['priority', 'Priority'],
		['updated_at', 'Updated'],
		['created_at', 'Created'],
		['due_date', 'Due date'],
		['title', 'Title']
	] as const;

	// Same row and panel styles as the folder chat list's menus.
	const subRow =
		'flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] outline-hidden';
	const subMenu = 'select-none z-50 max-h-80 overflow-y-auto';
	const iconButton =
		'relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0';
</script>

<svelte:window on:keydown={keys} />

{#snippet statusIcon(status: CustomStatus, className = 'size-3.5')}
	<StatusIcon
		glyph={status.glyph}
		color={status.color}
		emoji={status.icon}
		dot={!status.glyph}
		{className}
	/>
{/snippet}

{#snippet facetIcon(id: Facet)}
	{#if id === 'status'}
		<StatusIcon glyph="backlog" className="size-3.5 text-current!" />
	{:else if id === 'priority'}
		<PriorityIcon priority="high" />
	{:else if id === 'tags'}
		<TagIcon className="size-3.5" strokeWidth="1.5" />
	{:else if id === 'assignee'}
		<Icon name="user" class="size-3.5" />
	{:else if id === 'folder'}
		<Icon name="folder" class="size-3.5" />
	{:else}
		<Icon name="clock" class="size-3.5" />
	{/if}
{/snippet}

{#snippet groupMenu(
	label: string,
	value: TaskGrouping,
	choices: readonly TaskGrouping[],
	onSelect: (value: TaskGrouping) => void
)}
	<DropdownSub contentClass={subMenu} maxWidth={320} sideOffset={6}>
		<button slot="trigger" type="button" class={subRow}>
			<span class="min-w-0 flex-1 truncate text-start">{label}</span>
			<span class="truncate text-base-500 dark:text-base-400">{groupByLabel(value)}</span>
			<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
		</button>
		{#each choices as choice (choice)}
			<button
				type="button"
				role="menuitemradio"
				aria-checked={value === choice}
				on:click={() => onSelect(choice)}
			>
				<span class="flex-1 text-start">{groupByLabel(choice)}</span>
				{#if value === choice}<Check className="size-3! shrink-0" />{/if}
			</button>
		{/each}
	</DropdownSub>
{/snippet}

{#snippet chip(id: Facet)}
	{@const values = filterOptions.filter((option) => option.facet === id && option.checked)}
	<div
		class="inline-flex h-6 max-w-full items-center overflow-hidden rounded-full border border-base-100 bg-base-50/60 text-xs dark:border-base-850 dark:bg-base-850/50"
	>
		<span class="flex h-full items-center gap-1.5 pe-1.5 ps-2 text-base-500 dark:text-base-400">
			{@render facetIcon(id)}{$i18n.t(facets.find((item) => item.id === id)?.label ?? '')}
		</span>
		<span class="flex h-full items-center px-1 text-base-400 dark:text-base-500">
			{values.length > 1 ? $i18n.t('is any of') : $i18n.t('is')}
		</span>
		<button
			type="button"
			class="flex h-full min-w-0 items-center gap-1.5 px-1.5 text-base-700 transition-colors hover:bg-base-100 dark:text-base-200 dark:hover:bg-base-800"
			on:click={openFilter}
		>
			{#each values.slice(0, 3) as item}
				{#if item.status}{@render statusIcon(
						item.status,
						'size-3'
					)}{:else if item.priority}<PriorityIcon
						priority={item.priority}
						className="size-3"
					/>{:else if item.avatar}<img
						src={item.avatar}
						alt=""
						class="size-3.5 shrink-0 rounded-full object-cover"
					/>{:else if item.dot}<span class="size-1.5 shrink-0 rounded-full {item.dot}"></span>{/if}
			{/each}
			<span class="truncate"
				>{values.length > 2
					? $i18n.t('{{count}} selected', { count: values.length })
					: values.map((item) => item.label).join(', ')}</span
			>
		</button>
		<button
			type="button"
			class="flex h-full w-6 shrink-0 items-center justify-center border-s border-base-100 text-base-400 transition-colors hover:bg-base-100 hover:text-base-700 dark:border-base-850 dark:hover:bg-base-800 dark:hover:text-base-200"
			aria-label={$i18n.t('Remove filter')}
			on:click={() => clearFacet(id)}><XMark className="size-3" /></button
		>
	</div>
{/snippet}

<div bind:this={root} class="flex h-full min-h-0 flex-col">
	<!-- Search across the row, with filters and display beside it, as on the Chats tab. -->
	<div class="flex h-8 shrink-0 items-center gap-1 px-3 pb-1">
		<div class="sr-only" aria-live="polite" aria-atomic="true">
			{#if (query || filterCount) && loaded && !loading && !(tasks.length && hasMore)}
				{tasks.length === 0
					? $i18n.t('No tasks found')
					: tasks.length === 1
						? $i18n.t('1 item')
						: $i18n.t('{{count}} items', { count: tasks.length })}
			{/if}
		</div>
		<label
			class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
		>
			<Icon name="search" class="size-3.5 shrink-0" />
			<input
				class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
				bind:this={searchInput}
				bind:value={query}
				on:input={search}
				on:keydown={(event) => {
					if (event.isComposing || event.keyCode === 229) return;
					if (event.key === 'Enter') apply();
					if (event.key === 'Escape') {
						if (query) {
							query = '';
							apply();
						} else searchInput.blur();
					}
				}}
				aria-label={$i18n.t('Search Tasks')}
				placeholder={$i18n.t('Search Tasks')}
				maxlength="256"
			/>
			{#if query}
				<button
					type="button"
					class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
					aria-label={$i18n.t('Clear search')}
					on:mousedown|preventDefault
					on:click={() => {
						query = '';
						apply();
						searchInput?.focus();
					}}
				>
					<XMark className="size-3" strokeWidth="2" />
				</button>
			{/if}
		</label>

		<div class="flex shrink-0 items-center gap-1">
			<Dropdown
				bind:this={filterDropdown}
				bind:show={filterShow}
				align="end"
				onOpenChange={() => (filterQuery = '')}
			>
				<button
					bind:this={filterButton}
					type="button"
					class="{iconButton} {filterCount ? 'text-base-800 dark:text-base-100' : ''}"
					aria-label={$i18n.t('Filter')}
					title={`${$i18n.t('Filter')}  F`}
				>
					<svg
						class="size-3.75"
						viewBox="0 0 16 16"
						fill="none"
						stroke="currentColor"
						stroke-width="1.5"
						stroke-linecap="round"
						aria-hidden="true"><path d="M2.5 4h11M4.5 8h7M6.5 12h3" /></svg
					>
				</button>

				<DropdownMenu slot="content" className="w-48">
					{#each shownFacets as item (item.id)}
						{@const searchable = item.id === 'tags' || item.id === 'assignee'}
						<DropdownSub
							role={searchable ? 'dialog' : 'menu'}
							ariaLabel={$i18n.t(item.label)}
							contentClass={subMenu}
							maxWidth={item.id === 'assignee' ? 224 : 320}
							sideOffset={6}
						>
							<button slot="trigger" type="button" class={subRow}>
								<span class="text-base-500 dark:text-base-400">{@render facetIcon(item.id)}</span>
								<span class="min-w-0 flex-1 truncate text-start">{$i18n.t(item.label)}</span>
								{#if facetCount(item.id, filterOptions)}<span
										class="text-xs tabular-nums text-base-400"
										>{facetCount(item.id, filterOptions)}</span
									>{/if}
								<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
							</button>

							<!-- People are always searchable, as Owner is in Notes and the workspace lists. -->
							{#if item.id === 'assignee' || (searchable && facetOptions(item.id).length > 8)}
								<div class="flex h-[1.6875rem] items-center gap-2 px-2">
									<Icon name="search" class="size-3 shrink-0 text-base-400 dark:text-base-500" />
									<input
										class="min-w-0 flex-1 bg-transparent text-[0.8125rem] outline-none placeholder:text-base-400 dark:placeholder:text-base-500"
										aria-label={item.id === 'assignee'
											? $i18n.t('Find users')
											: $i18n.t('Find tags')}
										placeholder={item.id === 'assignee'
											? $i18n.t('Find users…')
											: $i18n.t('Find tags…')}
										bind:value={filterQuery}
									/>
								</div>
							{/if}
							<div
								role={searchable && facetOptions(item.id, filterQuery).length ? 'menu' : 'group'}
								class="dropdown-items"
							>
								{#each facetOptions(item.id, searchable ? filterQuery : '') as option (`${option.facet}:${option.value}`)}
									<button
										type="button"
										role={item.id === 'updated' ? 'menuitemradio' : 'menuitemcheckbox'}
										aria-checked={option.checked}
										on:click={() => toggleOption(option)}
									>
										{#if option.status}
											{@render statusIcon(option.status)}
										{:else if option.priority}
											<PriorityIcon priority={option.priority} />
										{:else if option.avatar}
											<img
												src={option.avatar}
												alt=""
												class="size-3.5 shrink-0 rounded-full object-cover"
											/>
										{:else if option.dot}
											<span class="flex size-3.5 shrink-0 items-center justify-center"
												><span class="size-2 rounded-full {option.dot}"></span></span
											>
										{/if}
										<span class="min-w-0 flex-1 truncate text-start" title={option.label}
											>{option.label}</span
										>
										{#if option.count != null}<span
												class="shrink-0 text-xs tabular-nums text-base-400">{option.count}</span
											>{/if}
										{#if option.checked}<Check className="size-3! shrink-0" />{/if}
									</button>
								{:else}
									<div class="px-2 py-1.5 text-xs text-base-400 dark:text-base-500">
										{$i18n.t('No results')}
									</div>
								{/each}
							</div>
						</DropdownSub>
					{/each}
					{#if filterCount}
						<hr class="border-base-50/30 dark:border-base-800/30" />
						<button
							type="button"
							on:click={() => {
								filterDropdown?.close();
								clear();
							}}
						>
							<XMark className="size-3.5" />{$i18n.t('Clear filters')}
						</button>
					{/if}
				</DropdownMenu>
			</Dropdown>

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
					<div class="px-2 pt-1.5 pb-0.5 text-xs text-base-400 dark:text-base-500">
						{$i18n.t('Layout')}
					</div>
					{#each [['list', $i18n.t('List'), 'list'], ['board', $i18n.t('Board'), 'grid']] as const as [value, label, icon]}
						<button
							type="button"
							role="menuitemradio"
							aria-checked={view === value}
							on:click={() => setView(value)}
						>
							<Icon name={icon} class="size-3.5" />
							<span class="flex-1 text-start">{label}</span>
							{#if view === value}<Check className="size-3! shrink-0" />{/if}
						</button>
					{/each}

					<hr class="border-base-50/30 dark:border-base-800/30" />

					{#if view === 'list'}
						{@render groupMenu($i18n.t('Grouping'), listBy, groupChoices, setGrouping)}
					{:else}
						{@render groupMenu(
							$i18n.t('Columns'),
							columnBy,
							groupChoices.filter((value) => value !== 'none'),
							setColumns
						)}
						{@render groupMenu(
							$i18n.t('Rows'),
							rowBy,
							groupChoices.filter((value) => value !== columnBy),
							setRows
						)}
					{/if}

					<DropdownSub contentClass={subMenu} maxWidth={320} sideOffset={6}>
						<button slot="trigger" type="button" class={subRow}>
							<span class="min-w-0 flex-1 truncate text-start">{$i18n.t('Ordering')}</span>
							<span class="truncate text-base-500 dark:text-base-400"
								>{$i18n.t(orderings.find(([value]) => value === sortBy)?.[1] ?? '')}</span
							>
							<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
						</button>
						{#each orderings as [value, label]}
							<button
								type="button"
								role="menuitemradio"
								aria-checked={sortBy === value}
								on:click={() => setSort(value)}
							>
								<span class="flex-1 text-start">{$i18n.t(label)}</span>
								{#if sortBy === value}<Check className="size-3! shrink-0" />{/if}
							</button>
						{/each}
						<hr class="border-base-50/30 dark:border-base-800/30" />
						{#each [['asc', 'Ascending'], ['desc', 'Descending']] as const as [value, label]}
							<button
								type="button"
								role="menuitemradio"
								aria-checked={sortDir === value}
								on:click={() => setSort(sortBy, value)}
							>
								<span class="flex-1 text-start">{$i18n.t(label)}</span>
								{#if sortDir === value}<Check className="size-3! shrink-0" />{/if}
							</button>
						{/each}
					</DropdownSub>

					{#if view === 'list' && listBy !== 'none'}
						<button
							type="button"
							role="menuitemcheckbox"
							aria-checked={showEmptyGroups}
							on:click={() => {
								showEmptyGroups = !showEmptyGroups;
								savePrefs();
							}}
						>
							<span class="flex-1 text-start">{$i18n.t('Show empty groups')}</span>
							{#if showEmptyGroups}<Check className="size-3! shrink-0" />{/if}
						</button>
					{/if}
					<button
						type="button"
						role="menuitemcheckbox"
						aria-checked={showPriority}
						on:click={() => {
							showPriority = !showPriority;
							savePrefs();
						}}
					>
						<span class="flex-1 text-start">{$i18n.t('Show priority')}</span>
						{#if showPriority}<Check className="size-3! shrink-0" />{/if}
					</button>
				</DropdownMenu>
			</Dropdown>

			{#if canCreate}
				<button
					type="button"
					class={iconButton}
					aria-label={$i18n.t('New task')}
					title={`${$i18n.t('New task')}  C`}
					on:click={() => (showCreate = true)}
				>
					<Plus className="size-3.5" strokeWidth="2" />
				</button>
			{/if}
		</div>
	</div>

	{#if filterCount}
		<div class="flex shrink-0 flex-wrap items-center gap-1 px-2.5 pb-1.5 md:px-3.5">
			{#each shownFacets as item (item.id)}
				{#if facetCount(item.id, filterOptions)}{@render chip(item.id)}{/if}
			{/each}
			<button
				type="button"
				class="flex size-5 items-center justify-center rounded-full text-base-400 transition-colors hover:text-base-600 dark:text-base-500 dark:hover:text-base-300"
				aria-label={$i18n.t('Clear filters')}
				title={$i18n.t('Clear filters')}
				on:click={clear}><XMark className="size-3" /></button
			>
		</div>
	{/if}

	<div class="min-h-0 flex-1">
		{#if !loaded}
			<div class="flex h-full items-center justify-center"><Spinner className="size-4" /></div>
		{:else if !tasks.length && !loading && view === 'list'}
			<div class="flex h-full flex-col items-center justify-center gap-1 px-6 pb-16 text-center">
				<div class="text-sm text-base-800 dark:text-base-100">
					{query || filterCount ? $i18n.t('No tasks found') : $i18n.t('No tasks yet')}
				</div>
				{#if !query && !filterCount}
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
		{:else if view === 'board'}
			<TaskBoard
				columns={boardColumns}
				rows={boardRows}
				inFolder={!!folder}
				{showPriority}
				{loading}
				{hasMore}
				collapsed={collapsedRows}
				onCollapse={(id) => toggleFolded(rowsKey, id, !!collapsedRows[id])}
				{collapsedColumns}
				onCollapseColumn={(id, isFolded) => toggleFolded(columnsKey, id, isFolded)}
				onOpen={open}
				onDrop={drop}
				onUpdate={(task, changes) => void update(task, changes)}
				onMore={() => load(true)}
				onReorder={onReorderStatuses && columnBy === 'status' && folder ? onReorderStatuses : null}
				onAddStatus={onManageStatuses && columnBy === 'status' && statuses
					? () => onManageStatuses?.(statuses ?? [])
					: null}
			/>
		{:else}
			<TaskList
				groups={listGroups}
				inFolder={!!folder}
				{showPriority}
				{collapsed}
				{loading}
				{hasMore}
				onCollapse={(id) => toggleFolded(listKey, id, !!collapsed[id])}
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
