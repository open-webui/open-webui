import type { Task, TaskPerson } from '$lib/apis/tasks';
import {
	NO_PRIORITY,
	priorities,
	priorityDefs,
	priorityKey,
	type CustomStatus,
	type FolderPriority,
	type StatusGlyph
} from '$lib/utils/folders';
import { tagDot } from '$lib/utils/tags';
import {
	categoryColor,
	categoryName,
	focusOrder,
	taskStatusDef,
	taskStatuses
} from '$lib/utils/tasks';

export type TaskGrouping = 'none' | 'status' | 'priority' | 'tags' | 'assignee' | 'folder';

// The groups' "Untagged" key, as in folder chat lists.
export const UNTAGGED = 'none';

export type TaskGroup = {
	id: string;
	// Empty when the list isn't grouped.
	label: string;
	status?: CustomStatus;
	priority?: FolderPriority;
	person?: TaskPerson | null;
	folder?: { icon?: string | null };
	// A tag's color dot, or the dashed one for "Untagged".
	dot?: string;
	// What moving a task into this group sets; a category picks each folder's first status with that glyph.
	set: {
		status?: string;
		category?: StatusGlyph | null;
		priority?: FolderPriority;
		assignee?: TaskPerson | null;
	} | null;
	tasks: Task[];
};

type Options = {
	// A folder's statuses when every task is in that folder; otherwise status groups are categories.
	statuses: CustomStatus[] | null;
	showEmpty: boolean;
	t: (key: string) => string;
};

export function groupTasks(tasks: Task[], by: TaskGrouping, { statuses, showEmpty, t }: Options) {
	let groups: TaskGroup[];
	if (by === 'status' && statuses) {
		groups = statuses.map((status) => ({
			id: `status:${status.id}`,
			label: status.name,
			status,
			set: { status: status.id },
			tasks: tasks.filter((task) => task.status === status.id)
		}));
	} else if (by === 'status') {
		groups = focusOrder.map((glyph) => ({
			id: `category:${glyph ?? 'none'}`,
			label: categoryName(glyph, t),
			status: {
				id: glyph ?? 'none',
				name: categoryName(glyph, t),
				glyph: glyph ?? undefined,
				color: categoryColor(glyph)
			},
			set: { category: glyph },
			tasks: tasks.filter((task) => (taskStatusDef(task, t).glyph ?? null) === glyph)
		}));
	} else if (by === 'priority') {
		const order = [...priorities, NO_PRIORITY] as FolderPriority[];
		const names = Object.fromEntries(priorityDefs(t).map((item) => [item.id, item.name]));
		groups = order.map((priority) => ({
			id: `priority:${priority}`,
			label: names[priority],
			priority,
			set: { priority },
			tasks: tasks.filter((task) => priorityKey(task.priority) === priority)
		}));
	} else if (by === 'tags') {
		// A task shows under each of its tags, as chats do; tag groups set nothing on a drop.
		const tags = new Map<string, Task['tags'][number]>();
		for (const task of tasks) for (const tag of task.tags ?? []) tags.set(tag.id, tag);
		groups = [...tags.values()]
			.sort((a, b) => a.name.localeCompare(b.name))
			.map((tag) => ({
				id: `tag:${tag.id}`,
				label: tag.name,
				dot: tagDot(tag),
				set: null,
				tasks: tasks.filter((task) => task.tags?.some((item) => item.id === tag.id))
			}));
		groups.push({
			id: `tag:${UNTAGGED}`,
			label: t('Untagged'),
			dot: 'border border-dashed border-base-400 dark:border-base-500',
			set: null,
			tasks: tasks.filter((task) => !task.tags?.length)
		});
	} else if (by === 'assignee') {
		const people = new Map<string, TaskPerson>();
		for (const task of tasks) if (task.assignee) people.set(task.assignee.id, task.assignee);
		groups = [...people.values()]
			.sort((a, b) => a.name.localeCompare(b.name))
			.map((person) => ({
				id: `assignee:${person.id}`,
				label: person.archived_at ? `${person.name} (${t('Archived')})` : person.name,
				person,
				// Nothing can be assigned to an archived person.
				set: person.archived_at ? null : { assignee: person },
				tasks: tasks.filter((task) => task.assignee_id === person.id)
			}));
		groups.push({
			id: 'assignee:none',
			label: t('Unassigned'),
			person: null,
			set: { assignee: null },
			tasks: tasks.filter((task) => !task.assignee_id)
		});
	} else if (by === 'folder') {
		const folders = new Map<string, NonNullable<Task['folder']>>();
		for (const task of tasks) if (task.folder) folders.set(task.folder.id, task.folder);
		groups = [...folders.values()]
			.sort((a, b) => a.name.localeCompare(b.name))
			.map((folder) => ({
				id: `folder:${folder.id}`,
				label: folder.name,
				folder,
				set: null,
				tasks: tasks.filter((task) => task.folder_id === folder.id)
			}));
	} else {
		return [{ id: 'all', label: '', set: null, tasks }];
	}
	// "No category" is only for statuses a folder left without one, so it never shows empty.
	return groups.filter(
		(group) => group.tasks.length || (showEmpty && group.id !== 'category:none')
	);
}

/** The status a task takes when moved into a category: its folder's first status with that glyph. */
export const statusForCategory = (
	task: Task,
	glyph: StatusGlyph | null,
	t: (key: string) => string
) =>
	taskStatuses(task.folder?.statuses, t).find((item) => (item.glyph ?? null) === glyph)?.id ?? null;
