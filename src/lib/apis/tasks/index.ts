import { WEBUI_API_BASE_URL } from '$lib/constants';
import type { StatusGlyph } from '$lib/utils/folders';
import type { FolderTag } from '$lib/utils/tags';

export type TaskPriority = 'urgent' | 'high' | 'medium' | 'low';

export type TaskPerson = { id: string; name: string; archived_at?: number | null };

export type Task = {
	id: string;
	folder_id: string;
	// Numbered per folder (#12); a moved task takes its new folder's next number.
	number: number;
	user_id: string;
	title: string;
	description: string | null;
	// An id from its folder's statuses, which also say its category (`folder.statuses`).
	status: string;
	priority: TaskPriority | null;
	assignee_id: string | null;
	// A plain date, YYYY-MM-DD.
	due_date: string | null;
	// Time in status, as folder chats keep it: when the current status began, and seconds banked per status.
	status_at: number;
	status_durations: Record<string, number> | null;
	// Set by the status's category: started on in progress or waiting, then done or canceled.
	started_at: number | null;
	completed_at: number | null;
	canceled_at: number | null;
	// data.description is the editor's own copy of the description, as a note's content is;
	// md is the description it was saved with, so a description changed elsewhere is noticed.
	data: {
		description?: { json: Record<string, unknown>; html: string; md: string } | null;
	} | null;
	meta: Record<string, unknown> | null;
	created_at: number;
	updated_at: number;
	folder: {
		id: string;
		user_id: string;
		name: string;
		icon?: string | null;
		statuses: unknown[];
	} | null;
	user: TaskPerson | null;
	assignee: TaskPerson | null;
	chat_count: number;
	write_access?: boolean | null;
	// Its folder owner's tags, so every task in a folder shares one set.
	tags: FolderTag[];
};

export type TaskPage = { tasks: Task[]; total: number; has_more: boolean };

export type TaskQuery = {
	folder_id?: string;
	assigned_to_me?: boolean;
	created_by_me?: boolean;
	search?: string;
	status?: string[];
	category?: string[];
	priority?: string[];
	assignee_id?: string[];
	folder?: string[];
	// Tag ids; 'none' keeps untagged tasks.
	tag?: string[];
	// Seconds; tasks changed since then.
	updated_at_gte?: number;
	sort_by?: string;
	sort_dir?: 'asc' | 'desc';
	page?: number;
};

export type TaskChanges = Partial<
	Pick<
		Task,
		| 'folder_id'
		| 'title'
		| 'description'
		| 'status'
		| 'priority'
		| 'assignee_id'
		| 'due_date'
		| 'data'
	>
>;

export type TaskHistoryEntry = {
	id: string;
	task_id: string;
	user_id: string | null;
	// One changed field. A value is what the task's field held; when it's an id
	// (status, assignee_id, folder_id), the name is what that was called then.
	field: string;
	old_value: string | null;
	new_value: string | null;
	old_name: string | null;
	new_name: string | null;
	created_at: number;
	user: TaskPerson | null;
};

export type TaskChat = {
	id: string;
	title: string;
	updated_at: number;
	created_at: number;
	user_id: string;
	owner_name: string | null;
	active: boolean;
	pending_approval: boolean;
};

// Throws the server's `detail`, as the other API clients do, so callers can toast it.
async function request<T>(token: string, path: string, method = 'GET', body?: object): Promise<T> {
	const res = await fetch(`${WEBUI_API_BASE_URL}/tasks${path}`, {
		method,
		headers: {
			Accept: 'application/json',
			'Content-Type': 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		},
		...(body ? { body: JSON.stringify(body) } : {})
	});
	const json = await res.json().catch(() => null);
	if (!res.ok) {
		console.error(json);
		throw json?.detail ?? `${res.status}`;
	}
	return json;
}

export const getTasks = (token: string, query: TaskQuery = {}) => {
	const params = new URLSearchParams();
	for (const [key, value] of Object.entries(query)) {
		if (Array.isArray(value)) value.forEach((item) => params.append(key, item));
		else if (value !== undefined && value !== null && value !== '' && value !== false)
			params.set(key, String(value));
	}
	return request<TaskPage>(token, `/?${params}`);
};

export const getTaskAssignees = (token: string, folderId: string, query = '') =>
	request<TaskPerson[]>(token, `/assignees?${new URLSearchParams({ folder_id: folderId, query })}`);

// Tasks in a folder and its subfolders; they're deleted with the folder.
export const countFolderTasks = (token: string, folderId: string) =>
	request<{ count: number }>(token, `/count?${new URLSearchParams({ folder_id: folderId })}`);

export const createTask = (
	token: string,
	form: TaskChanges & { folder_id: string; title: string; tags?: string[] }
) => request<Task>(token, '/create', 'POST', form);

// Tags on the tasks the user can read, or one folder's, with how many tasks carry each.
export const getTaskTags = (token: string, folderId: string | null = null) =>
	request<FolderTag[]>(
		token,
		`/tags?${new URLSearchParams(folderId ? { folder_id: folderId } : {})}`
	);

export const getTaskTagsById = (token: string, id: string) =>
	request<FolderTag[]>(token, `/id/${id}/tags`);

export const addTaskTagById = (token: string, id: string, name: string) =>
	request<FolderTag[]>(token, `/id/${id}/tags`, 'POST', { name });

export const deleteTaskTagById = (token: string, id: string, name: string) =>
	request<FolderTag[]>(token, `/id/${id}/tags`, 'DELETE', { name });

export const updateTaskTagColorById = (token: string, id: string, name: string, color: string) =>
	request<FolderTag[]>(token, `/id/${id}/tags`, 'PATCH', { name, color });

export const getTaskById = (token: string, id: string) =>
	request<Task>(token, `/id/${encodeURIComponent(id)}`);

// Only the fields given change; null clears one.
export const updateTaskById = (token: string, id: string, changes: TaskChanges) =>
	request<Task>(token, `/id/${id}/update`, 'POST', changes);

export const deleteTaskById = (token: string, id: string) =>
	request<boolean>(token, `/id/${id}/delete`, 'DELETE');

export const getTaskHistory = (token: string, id: string) =>
	request<TaskHistoryEntry[]>(token, `/id/${id}/history`);

export const getTaskChats = (token: string, id: string) =>
	request<TaskChat[]>(token, `/id/${id}/chats`);
