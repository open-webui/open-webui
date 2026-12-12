import type { ChatParticipant } from '$lib/apis/folders';
import { tagColors, type FolderTag, type TagColor } from './tags';

// Folder list and board views page through a folder's chats this many at a time.
export const FOLDER_PAGE_SIZE = 50;
/** The parts of a folder's own page. */
export type FolderSection =
	| 'overview'
	| 'files'
	| 'chats'
	| 'tasks'
	| 'notes'
	| 'automations'
	| 'knowledge';
export type FolderActivity = 'unread' | 'generating' | 'waiting_for_approval' | 'idle';

// Chats only have "No status" built in; every other status is defined per folder.
// A chat's status is null when it has none; 'none' is only the key for that group, column and filter.
export const NO_STATUS = 'none';
export const statusGlyphs = [
	'backlog',
	'todo',
	'in_progress',
	'waiting',
	'done',
	'canceled'
] as const;
export type StatusGlyph = (typeof statusGlyphs)[number];
export type FolderStatus = string;
// A status shows an emoji when `icon` is set, otherwise its glyph in its color, or a muted dash when it has none.
// For tasks the glyph is also the status's category; a status without one has no category.
export type CustomStatus = {
	id: string;
	name: string;
	glyph?: StatusGlyph;
	color?: TagColor;
	icon?: string;
};
export type StatusDef = CustomStatus & { custom: boolean };
/** An entry of meta.statuses: a folder status, or `{ id: NO_STATUS }` marking where "No status" sits. */
export type StatusEntry = CustomStatus | { id: typeof NO_STATUS };

// Ready-made statuses offered as suggestions when adding statuses; folders start with none.
export const suggestedStatuses: CustomStatus[] = [
	{ id: 'backlog', name: 'Backlog', glyph: 'backlog', color: 'gray' },
	{ id: 'todo', name: 'To do', glyph: 'todo', color: 'gray' },
	{ id: 'in_progress', name: 'In progress', glyph: 'in_progress', color: 'amber' },
	{ id: 'waiting', name: 'Waiting', glyph: 'waiting', color: 'blue' },
	{ id: 'done', name: 'Done', glyph: 'done', color: 'violet' }
];
export const customStatuses = (meta?: { statuses?: unknown } | null): CustomStatus[] => {
	const seen = new Set<string>([NO_STATUS]);
	return (Array.isArray(meta?.statuses) ? meta.statuses : [])
		.filter(
			(item) =>
				!!item &&
				typeof item.id === 'string' &&
				typeof item.name === 'string' &&
				!seen.has(item.id) &&
				!!seen.add(item.id)
		)
		.map((item) => ({
			id: item.id,
			name: item.name,
			glyph: statusGlyphs.includes(item.glyph) ? item.glyph : undefined,
			color: tagColors.includes(item.color) ? item.color : 'gray',
			icon: typeof item.icon === 'string' && item.icon ? item.icon : undefined
		}));
};

// "No status" first, then the folder's statuses in its own order (matches the server).
export const statusDefs = (
	meta: { statuses?: unknown } | null | undefined,
	t: (key: string) => string
): StatusDef[] => [
	{ id: NO_STATUS, name: t('No status'), custom: false },
	...customStatuses(meta).map((item) => ({ ...item, custom: true }))
];

// Grouped views follow the folder's order; a `{ id: 'none' }` entry in meta.statuses places
// "No status", which otherwise goes last. The server already skips that entry.
export const groupedStatusDefs = (
	meta: { statuses?: unknown } | null | undefined,
	t: (key: string) => string
): StatusDef[] => {
	const [none, ...custom] = statusDefs(meta, t);
	const statuses = Array.isArray(meta?.statuses) ? meta.statuses : [];
	const marker = statuses.findIndex((item) => item?.id === NO_STATUS);
	const at =
		marker < 0 ? custom.length : customStatuses({ statuses: statuses.slice(0, marker) }).length;
	return [...custom.slice(0, at), none, ...custom.slice(at)];
};

// Priorities are fixed, most urgent first. A chat's priority is null when it has none;
// 'none' is only the key for that group, column and filter, like NO_STATUS.
export const NO_PRIORITY = 'none';
export const priorities = ['urgent', 'high', 'medium', 'low'] as const;
/** A priority, or NO_PRIORITY as a group, column or filter key. */
export type FolderPriority = (typeof priorities)[number] | typeof NO_PRIORITY;
export type PriorityDef = { id: FolderPriority; name: string };
// Picker order.
export const priorityDefs = (t: (key: string) => string): PriorityDef[] => [
	{ id: NO_PRIORITY, name: t('No priority') },
	{ id: 'urgent', name: t('Urgent') },
	{ id: 'high', name: t('High') },
	{ id: 'medium', name: t('Medium') },
	{ id: 'low', name: t('Low') }
];
export const priorityKey = (priority?: string | null): FolderPriority =>
	(priorities as readonly string[]).includes(priority ?? '')
		? (priority as FolderPriority)
		: NO_PRIORITY;

export const newStatusId = () => `s_${Math.random().toString(36).slice(2, 10)}`;

export const glyphColor: Record<TagColor, string> = {
	gray: 'text-gray-400 dark:text-gray-500',
	blue: 'text-blue-500',
	violet: 'text-violet-500',
	pink: 'text-pink-500',
	red: 'text-red-500',
	amber: 'text-amber-500',
	green: 'text-green-500',
	teal: 'text-teal-500'
};

export type WorkspaceChat = {
	id: string;
	title: string;
	user_id: string;
	owner_name?: string;
	tags: FolderTag[];
	status: FolderStatus | null;
	/** When the chat would have entered its status if all its time there were one stretch (seconds); earlier stretches count, so going back doesn't reset it. Null for no status or older chats. */
	status_since?: number | null;
	/** When the current stretch in this status began (seconds). */
	status_entered_at?: number | null;
	/** Earlier time per status, in seconds, from before the current stretch. */
	status_durations?: Record<string, number>;
	priority?: Exclude<FolderPriority, typeof NO_PRIORITY> | null;
	updated_at: number;
	created_at: number;
	last_read_at?: number | null;
	participants?: ChatParticipant[];
	active?: boolean;
	pending_approval?: boolean;
	search_snippet?: string | null;
	/** Set when an automation made this chat. */
	automation_id?: string | null;
};
export const statusKey = (status?: FolderStatus | null) => status ?? NO_STATUS;

// Folder editors may change any chat's tags, status and priority; others only their own.
// The folder view shares this check as context; the server enforces the same rule.
export type CanEditChat = (chat: Pick<WorkspaceChat, 'user_id'>) => boolean;

export type WorkspacePage = { chats: WorkspaceChat[]; total: number; has_more: boolean };
export type FolderUser = { id: string; name: string; count: number };

export type FolderSort = 'manual' | 'name' | 'updated_at' | 'created_at';

// Manual sort follows the saved order, and folders missing from it go last, by name.
// Time sorts put the newest first.
export const sortFolders = <
	T extends { id: string; name?: string; updated_at?: number; created_at?: number }
>(
	folders: T[],
	order: string[] = [],
	sort: FolderSort = 'manual'
): T[] => {
	const saved = sort === 'manual' ? order : [];
	const position = new Map(saved.map((id, index) => [id, index]));
	return [...folders].sort(
		(a, b) =>
			(sort === 'updated_at' || sort === 'created_at' ? (b[sort] ?? 0) - (a[sort] ?? 0) : 0) ||
			(position.get(a.id) ?? saved.length) - (position.get(b.id) ?? saved.length) ||
			(a.name ?? '').localeCompare(b.name ?? '', undefined, {
				numeric: true,
				sensitivity: 'base'
			})
	);
};

/** Whether a folder, or one inside it, is on a directory. */
export const hasDirectory = (folders: any[], id: string): boolean =>
	folders.some(
		(folder) =>
			(folder.id === id && !!folder.directory) ||
			(folder.parent_id === id && hasDirectory(folders, folder.id))
	);

export const isChatUnread = (chat: WorkspaceChat) =>
	(chat.last_read_at ?? 0) === 0 || chat.updated_at > (chat.last_read_at ?? 0);
