import { getAccessToken } from '$lib/stores/session';
import { WEBUI_API_BASE_URL } from '$lib/constants';

export type InboxItem = {
	id: string;
	event_type: string;
	actor_type: 'user' | 'system';
	actor: { id: string; name: string } | null;
	resource_type: string | null;
	resource_id: string | null;
	object_type: string | null;
	object_id: string | null;
	title: string;
	preview: string;
	data: {
		message?: string;
		message_id?: string;
		model_name?: string;
		parent_id?: string;
		start_at?: number;
		target_type?: string;
		target_id?: string;
	};
	created_at: string;
	seen_at: string | null;
	read_at: string | null;
	is_new?: boolean;
};

export type InboxPage = {
	items: InboxItem[];
	next_cursor: string | null;
	count?: number;
	acknowledged_count?: number;
	acknowledged_at?: string;
};

export async function inboxRequest<T>(path: string, method = 'GET'): Promise<T> {
	const response = await fetch(`${WEBUI_API_BASE_URL}/notifications/inbox${path}`, {
		method,
		headers: {
			...(getAccessToken() && { Authorization: `Bearer ${getAccessToken()}` }),
			Accept: 'application/json'
		}
	});
	if (!response.ok) {
		const error = await response.json().catch(() => ({}));
		throw new Error(error.detail || 'Could not load inbox');
	}
	return response.json();
}

// Preserve dynamically translated labels for i18n extraction.
// t('{{name}} commented')
// t('{{name}} replied')
// t('{{name}} mentioned you')
// t('{{modelName}} mentioned you')
// t('Upcoming event')
// t('Automation failed')
// t('{{name}} assigned you a task')
// t('Announcement')
export const inboxLabels: Record<string, string> = {
	'comment.created': '{{name}} commented',
	'comment.replied': '{{name}} replied',
	'comment.mentioned': '{{name}} mentioned you',
	'channel.mentioned': '{{name}} mentioned you',
	'chat.mentioned': '{{modelName}} mentioned you',
	'channel.replied': '{{name}} replied',
	'calendar.alert_triggered': 'Upcoming event',
	'automation.run_failed': 'Automation failed',
	'task.assigned': '{{name}} assigned you a task',
	'system.announcement': 'Announcement'
};
