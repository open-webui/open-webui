import dayjs from 'dayjs';
import type { Task } from '$lib/apis/tasks';
import { customStatuses, suggestedStatuses, type CustomStatus, type StatusGlyph } from './folders';

// The workflow of a folder without statuses of its own (DEFAULT_TASK_STATUSES in models/tasks.py).
// The ids are the glyphs, so tasks keep their status when the folder later saves these.
// Literal $i18n.t calls, so i18n:parse keeps the keys.
export const defaultTaskStatuses = (t: (key: string) => string): CustomStatus[] => [
	{ id: 'backlog', name: t('Backlog'), glyph: 'backlog', color: 'gray' },
	{ id: 'todo', name: t('To do'), glyph: 'todo', color: 'gray' },
	{ id: 'in_progress', name: t('In progress'), glyph: 'in_progress', color: 'amber' },
	{ id: 'done', name: t('Done'), glyph: 'done', color: 'violet' },
	{ id: 'canceled', name: t('Canceled'), glyph: 'canceled', color: 'gray' }
];

/** A folder's statuses, or the default workflow when it has none. */
export const taskStatuses = (statuses: unknown, t: (key: string) => string): CustomStatus[] => {
	const own = customStatuses({ statuses });
	return own.length ? own : defaultTaskStatuses(t);
};

/** How a task's status looks, from its own folder's statuses (lists can mix folders). */
export const taskStatusDef = (task: Task, t: (key: string) => string): CustomStatus =>
	taskStatuses(task.folder?.statuses, t).find((item) => item.id === task.status) ?? {
		id: task.status,
		name: task.status
	};

/** When the task would have entered its status had all its time there been one stretch, as for chats. */
export const taskStatusSince = (task: Task) =>
	task.status_at - (task.status_durations?.[task.status] ?? 0);

// Views across folders group by category in workflow order, as Linear's statuses run:
// backlog to done, then canceled; null, a status without a category, comes last.
export const focusOrder: (StatusGlyph | null)[] = [
	'backlog',
	'todo',
	'in_progress',
	'waiting',
	'done',
	'canceled',
	null
];

/** A category's color: the one its ready-made status uses (To do gray, In progress amber, …). */
export const categoryColor = (glyph: StatusGlyph | null) =>
	[...defaultTaskStatuses((key) => key), ...suggestedStatuses].find((item) => item.glyph === glyph)
		?.color;

export const categoryName = (glyph: StatusGlyph | null, t: (key: string) => string) =>
	glyph
		? {
				backlog: t('Backlog'),
				todo: t('To do'),
				in_progress: t('In progress'),
				waiting: t('Waiting'),
				done: t('Done'),
				canceled: t('Canceled')
			}[glyph]
		: t('No category');

/** "#12" inside its folder, "Web #12" elsewhere. */
export const taskLabel = (task: Pick<Task, 'number' | 'folder'>, inFolder = false) =>
	inFolder || !task.folder ? `#${task.number}` : `${task.folder.name} #${task.number}`;

/** Due dates turn red on the day and after, amber within the week. */
export const dueTone = (date: string | null) => {
	if (!date) return '';
	const days = dayjs(date).startOf('day').diff(dayjs().startOf('day'), 'day');
	if (days <= 0) return 'text-red-500';
	if (days < 7) return 'text-amber-500';
	return 'text-base-500 dark:text-base-400';
};

export const formatDue = (date: string) =>
	dayjs(date).format(dayjs(date).year() === dayjs().year() ? 'MMM D' : 'MMM D, YYYY');
