import { v4 as uuid } from 'uuid';
import type { Socket } from 'socket.io-client';
import { WEBUI_API_BASE_URL } from '$lib/constants';
import { signBrowserChallenge } from './sessionBinding';

type BrowserSession = { expires_at: number };

// Browser sessions only track expiry. Only the native bridge supplies a bearer.
let nativeToken = '';
let session: BrowserSession | null = null;
let renewAt = Infinity;
let generation = 0;
let revision = 0;
let renewal: Promise<BrowserSession | null> | undefined;
let channel: BroadcastChannel | undefined;
let lastActivityReport = -Infinity;
const renewListeners = new Set<(request_id: string) => void>();

export function onSessionRenew(listener: (request_id: string) => void) {
	renewListeners.add(listener);
}

export const getAccessToken = () => nativeToken;
export const hasSession = () => session !== null;
export const sessionRevision = () => revision;
export const expiresSoon = () => hasSession() && Date.now() >= renewAt;

function remember(expires_at: number) {
	revision++;
	const expiry = expires_at * 1000;
	// If an early refresh hit the session deadline, wait until expiry before retrying.
	const atDeadline = session?.expires_at === expires_at && expiresSoon();
	const lead = Math.min(60_000, Math.max(0, expiry - Date.now()) / 3);
	renewAt = atDeadline ? expiry : expiry - lead;
	session = { expires_at };
	return session;
}

export function setBrowserSession(expiresAt: number) {
	generation++;
	lastActivityReport = -Infinity;
	nativeToken = '';
	remember(expiresAt);
}

export function setNativeSession(token: string, expiresAt: number | null) {
	generation++;
	nativeToken = token;
	remember(expiresAt ?? Infinity);
}

export function clearAccessToken(notify = true) {
	generation++;
	revision++;
	nativeToken = '';
	session = null;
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
		if (data === 'activity') {
			lastActivityReport = performance.now();
			return;
		}
		if (data?.type === 'session:refresh' && typeof data.request_id === 'string') {
			if (!hasSession() || nativeToken) return;
			for (const listener of renewListeners) listener(data.request_id);
			return;
		}
		if (data !== 'logout' && data !== 'login') return;
		clearAccessToken(false);
		if (data === 'logout') location.replace('/auth?state=logout');
		// Reloading the signed-out page would not restore the session.
		else if (new URLSearchParams(location.search).get('state') === 'logout')
			location.replace('/auth');
		else location.reload();
	};
	return () => channel?.close();
}

export function watchBrowserActivity(timeoutSeconds: number) {
	if (!(timeoutSeconds > 0)) return () => {};

	// A scroll event can also be caused by auto-scrolling a streaming response.
	// Listen to the input that caused the scroll instead.
	const events = ['pointerdown', 'keydown', 'wheel', 'touchmove'];
	const interval = Math.min(60_000, (timeoutSeconds * 1000) / 4);
	const report = async (event: Event) => {
		if (!event.isTrusted || document.hidden || !session || nativeToken) return;
		const now = performance.now();
		if (now - lastActivityReport < interval) return;
		lastActivityReport = now;
		const expected = generation;
		try {
			const response = await fetch(`${WEBUI_API_BASE_URL}/auths/sessions/activity`, {
				method: 'POST',
				credentials: 'same-origin',
				cache: 'no-store'
			});
			if (response.ok && generation === expected) channel?.postMessage('activity');
		} catch {
			// Retry on the next interaction, never from a background timer.
			if (generation === expected) lastActivityReport = now - interval + 1000;
		}
	};
	for (const name of events)
		window.addEventListener(name, report, { capture: true, passive: true });
	return () => {
		for (const name of events) window.removeEventListener(name, report, true);
	};
}

const LOCK_KEY = 'webui-session-lock';
const REQUEST_ID_KEY = 'webui-session-request-id';
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
const lockHolder = () => JSON.parse(localStorage.getItem(LOCK_KEY) ?? 'null');

// Web Locks need HTTPS or localhost, so plain-HTTP tabs take turns through localStorage.
async function withStorageLock<T>(operation: () => Promise<T>): Promise<T> {
	const id = uuid();
	const release = () => {
		if (lockHolder()?.id === id) localStorage.removeItem(LOCK_KEY);
	};
	// A page closed or left mid-renewal never reaches finally.
	window.addEventListener('pagehide', release);
	for (;;) {
		const holder = lockHolder();
		if (!holder || holder.expires < Date.now()) {
			localStorage.setItem(LOCK_KEY, JSON.stringify({ id, expires: Date.now() + 15_000 }));
			await sleep(50);
			if (lockHolder()?.id === id) break;
		}
		await sleep(50 + Math.random() * 100);
	}
	try {
		return await operation();
	} finally {
		window.removeEventListener('pagehide', release);
		release();
	}
}

export async function withSessionLock<T>(operation: () => Promise<T>): Promise<T> {
	return navigator.locks
		? await navigator.locks.request('webui-session', operation)
		: withStorageLock(operation);
}

export async function completeBrowserSignIn(response: Response) {
	const result = await response.json();
	if (response.headers.get('X-WebUI-Session-Binding') !== 'required') return result;
	const bound = await renewBrowserSession(window.fetch);
	if (!bound) throw new Error('Could not bind this browser. Please sign in again.');
	return { ...result, ...bound };
}

export function renewBrowserSession(
	fetcher: typeof fetch,
	socket?: Socket | null
): Promise<BrowserSession | null> {
	if (renewal) return renewal;
	const expected = generation;
	renewal = withSessionLock(async () => {
		if (generation !== expected) return session;
		// Reuse the id of a renewal that a closed page never finished.
		const request_id = localStorage.getItem(REQUEST_ID_KEY) ?? uuid();
		localStorage.setItem(REQUEST_ID_KEY, request_id);
		const socket_id = socket?.connected ? socket.id : undefined;
		const post = (proof?: Awaited<ReturnType<typeof signBrowserChallenge>>) =>
			fetcher(`${WEBUI_API_BASE_URL}/auths/sessions/refresh/browser`, {
				method: 'POST',
				credentials: 'same-origin',
				cache: 'no-store',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ request_id, proof, socket_id })
			});
		const request = async () => {
			const response = await post();
			if (response.status !== 428 || generation !== expected) return response;
			const proof = await signBrowserChallenge((await response.json()).detail);
			if (!proof || generation !== expected) return null;
			return post(proof);
		};
		// A lost response needs the same request id but a fresh challenge.
		const response = await request().catch((error) => {
			if (error instanceof TypeError && generation === expected) return request();
			throw error;
		});
		if (generation !== expected) return session;
		if (!response || response.status === 401) return null;
		if (!response.ok) throw new Error(`Session refresh failed (${response.status})`);
		localStorage.removeItem(REQUEST_ID_KEY);
		const result: BrowserSession | null = await response.json();
		if (generation !== expected) return session;
		if (!result) return null;
		if (!Number.isFinite(result.expires_at)) throw new Error('Invalid session expiry');
		remember(result.expires_at);
		for (const listener of renewListeners) listener(request_id);
		channel?.postMessage({ type: 'session:refresh', request_id });
		if (socket_id && socket?.connected && socket.id === socket_id) {
			// Finish before another tab rotates the same cookie and replaces the refresh record.
			// A missed acknowledgement must not undo a successful HTTP refresh.
			await socket
				.timeout(5000)
				.emitWithAck('session:refresh', request_id)
				.catch(() => false);
		}
		return session;
	}).finally(() => {
		renewal = undefined;
	});
	return renewal;
}
