import { WEBUI_API_BASE_URL } from '$lib/constants';

export type ActivityActor = {
	type: 'user' | 'model' | 'app' | 'webhook' | 'automation';
	id: string | null;
	name: string;
};

export type ActivityItem = {
	id: string;
	type: string;
	// Epoch seconds.
	created_at: number;
	actor: ActivityActor;
	object: { type: string; id: string; title: string; number?: number };
	target: { type: string; id: string; title: string } | null;
	data: Record<string, any>;
	count: number;
};

export type ActivityView = {
	show:
		| ''
		| 'chats'
		| 'automations'
		| 'tasks'
		| 'channels'
		| 'comments'
		| 'notes'
		| 'calendar'
		| 'knowledge'
		| 'workspace'
		| 'teams';
	actor: '' | 'me' | 'people' | 'agents';
	sort: '' | 'last_activity';
};

export const getActivity = async (
	token: string = '',
	limit = 5,
	view: Partial<ActivityView> = {},
	// Admins only: what this user did, instead of your own feed.
	userId = '',
	// The previous page's next_cursor, for the page after it.
	cursor = ''
): Promise<{ items: ActivityItem[]; more_waiting: boolean; next_cursor: string | null }> => {
	const query = new URLSearchParams({ limit: String(limit) });
	if (view.show) query.set('show', view.show);
	if (view.actor) query.set('actor', view.actor);
	if (view.sort) query.set('sort', view.sort);
	if (userId) query.set('user_id', userId);
	if (cursor) query.set('cursor', cursor);
	const res = await fetch(`${WEBUI_API_BASE_URL}/activity/?${query}`, {
		headers: {
			Accept: 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		}
	});
	if (!res.ok) throw await res.json();
	return res.json();
};

/** A chat of yours that stopped until you approve a tool call or answer a question. */
export type WaitingChat = {
	id: string;
	title: string;
	updated_at: number;
	question: boolean;
};

export const getWaitingChats = async (
	token: string = '',
	limit = 5
): Promise<{ items: WaitingChat[]; more: boolean }> => {
	const res = await fetch(`${WEBUI_API_BASE_URL}/activity/waiting?limit=${limit}`, {
		headers: {
			Accept: 'application/json',
			...(token && { authorization: `Bearer ${token}` })
		}
	});
	if (!res.ok) throw await res.json();
	return res.json();
};
