import { get, writable } from 'svelte/store';
import { WEBUI_API_BASE_URL } from '$lib/constants';
import { getAccessToken } from '$lib/stores/session';

type Confirmation = {
	action: 'key' | 'device';
	finish: (confirmed: boolean) => void;
};

export const confirmation = writable<Confirmation | null>(null);

// Retry only a request the server explicitly rejected before performing the action.
export async function confirmedPost(path: string, action: Confirmation['action']) {
	const send = () => {
		const token = getAccessToken();
		return fetch(`${WEBUI_API_BASE_URL}${path}`, {
			method: 'POST',
			credentials: 'same-origin',
			headers: token ? { Authorization: `Bearer ${token}` } : {}
		});
	};
	const response = await send();
	if (response.status !== 403) return response;
	const error = await response
		.clone()
		.json()
		.catch(() => null);
	if (error?.detail !== 'reauthentication_required') return response;
	if (get(confirmation)) throw new Error('Another confirmation is in progress.');
	const verified = await new Promise<boolean>((resolve) => {
		confirmation.set({
			action,
			finish: (confirmed) => {
				confirmation.set(null);
				resolve(confirmed);
			}
		});
	});
	if (!verified) throw new DOMException('Confirmation cancelled.', 'AbortError');
	return send();
}
