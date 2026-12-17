import { v4 as uuid } from 'uuid';
import { WEBUI_API_BASE_URL } from '$lib/constants';

type Access = { token: string; expires_at: number | null };

// Only the current page holds a bearer token. Other tabs and reloads use the HttpOnly cookie.
let access: Access | null = null;
let renewAt = Infinity;
let generation = 0;
let renewal: Promise<Access | null> | undefined;
let channel: BroadcastChannel | undefined;

export const getAccessToken = () => access?.token ?? '';
export const expiresSoon = () => Boolean(access && Date.now() >= renewAt);

function remember(value: Access) {
	access = value;
	// Near the absolute session deadline, refreshing cannot extend the final access token.
	const expiry = value.expires_at ? value.expires_at * 1000 : Infinity;
	renewAt = expiry - (expiry - Date.now() > 60_000 ? 60_000 : 0);
}

export function setAccessToken(token: string, expires_at: number | null) {
	generation++;
	remember({ token, expires_at });
}

export function clearAccessToken(notify = true) {
	generation++;
	access = null;
	if (notify) channel?.postMessage('logout');
}

export function notifySignIn() {
	channel?.postMessage('login');
}

export function watchSession() {
	// Remove the old credential on upgrade without reading it.
	localStorage.removeItem('token');
	channel = new BroadcastChannel('webui-session');
	channel.onmessage = ({ data }) => {
		if (data !== 'logout' && data !== 'login') return;
		clearAccessToken(false);
		if (data === 'logout') location.replace('/auth?state=logout');
		else location.reload();
	};
	return () => channel?.close();
}

export async function withSessionLock<T>(operation: () => Promise<T>): Promise<T> {
	return navigator.locks ? await navigator.locks.request('webui-session', operation) : operation();
}

export function renewBrowserSession(fetcher: typeof fetch): Promise<Access | null> {
	if (renewal) return renewal;
	const expected = generation;
	renewal = withSessionLock(async () => {
		if (generation !== expected) return access;
		const body = JSON.stringify({ request_id: uuid() });
		const request = () =>
			fetcher(`${WEBUI_API_BASE_URL}/auths/sessions/refresh/browser`, {
				method: 'POST',
				credentials: 'same-origin',
				cache: 'no-store',
				headers: { 'Content-Type': 'application/json' },
				body
			});
		// Retry a lost response with the same id, so a committed rotation can be recovered.
		const response = await request().catch(() => request());
		if (generation !== expected) return access;
		if (response.status === 401) return null;
		if (!response.ok) throw new Error(`Session refresh failed (${response.status})`);
		const result: Access | null = await response.json();
		if (generation !== expected) return access;
		if (result?.token) remember(result);
		return result;
	}).finally(() => {
		renewal = undefined;
	});
	return renewal;
}
