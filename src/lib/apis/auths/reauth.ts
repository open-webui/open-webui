import { get, writable } from 'svelte/store';
import { WEBUI_API_BASE_URL } from '$lib/constants';
import { getAccessToken } from '$lib/stores/session';

type Confirmation = {
	action: 'key' | 'device' | 'settings';
	deviceName?: string;
	finish: (confirmed: boolean) => void;
};

export const confirmation = writable<Confirmation | null>(null);

export async function beginDeviceLogin(id: string) {
	const response = await fetch(
		`${WEBUI_API_BASE_URL}/auths/sessions/${encodeURIComponent(id)}/login`,
		{
			method: 'POST',
			credentials: 'same-origin'
		}
	);
	if (!response.ok) throw new Error((await response.json()).detail);
}

// Retry only a request the server explicitly rejected before performing the action.
export async function confirmedPost(
	path: string,
	action: Confirmation['action'],
	body?: object,
	token = getAccessToken()
) {
	const payload = JSON.stringify(body);
	const send = (confirmDevice = false) => {
		const url = `${WEBUI_API_BASE_URL}${path}` + (confirmDevice ? '?confirm=true' : '');
		return fetch(url, {
			method: 'POST',
			credentials: 'same-origin',
			headers: {
				...(payload && { 'Content-Type': 'application/json' }),
				...(token && { Authorization: `Bearer ${token}` })
			},
			body: payload
		});
	};
	let response = await send();
	let approved = false;
	// Approving the app and confirming identity can both be required, in that order.
	for (let round = 0; round < 2 && response.status === 403; round++) {
		const error = await response
			.clone()
			.json()
			.catch(() => null);
		const confirmDevice = action === 'device' && error?.detail?.code === 'confirm_device_login';
		if (!confirmDevice && error?.detail !== 'reauthentication_required') return response;
		if (get(confirmation)) throw new Error('Another confirmation is in progress.');
		const verified = await new Promise<boolean>((resolve) => {
			confirmation.set({
				action,
				deviceName: confirmDevice ? error.detail.name : undefined,
				finish: (confirmed) => {
					confirmation.set(null);
					resolve(confirmed);
				}
			});
		});
		if (!verified) throw new DOMException('Confirmation cancelled.', 'AbortError');
		token = getAccessToken() || token;
		approved ||= confirmDevice;
		response = await send(approved);
	}
	return response;
}
