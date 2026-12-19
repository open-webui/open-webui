import { get } from 'svelte/store';
import { socket as appSocket } from '$lib/stores';
import { onSessionRenew, renewBrowserSession } from '$lib/stores/session';
import type { MachineTarget } from './index';

const TOKEN_EXPIRED_CLOSE_CODE = 4012;
const cookieSockets = new Set<WebSocket>();

onSessionRenew((request_id) => {
	const message = JSON.stringify({ type: 'session:refresh', request_id });
	for (const socket of cookieSockets) {
		if (socket.readyState !== WebSocket.OPEN) continue;
		try {
			socket.send(message);
		} catch {
			/* Ignore sockets closing mid-send. */
		}
	}
});

export async function reconnectOnExpiredToken(
	event: CloseEvent,
	isActive: () => boolean,
	reconnect: () => void,
	onRetry?: () => void
): Promise<boolean> {
	if (event.code !== TOKEN_EXPIRED_CLOSE_CODE) return false;
	let delay = 1000;
	while (isActive()) {
		try {
			const renewed = await renewBrowserSession(window.fetch, get(appSocket));
			if (!isActive()) return true;
			if (!renewed) return false;
			reconnect();
			return true;
		} catch {
			if (!isActive()) return true;
			onRetry?.();
			await new Promise((resolve) => setTimeout(resolve, delay));
			delay = Math.min(delay * 2, 30000);
		}
	}
	return true;
}

export function assignTerminalChat(socket: WebSocket, chatId: string): Promise<void> {
	return new Promise((resolve, reject) => {
		const finish = (error?: Error) => {
			clearTimeout(timeout);
			socket.removeEventListener('message', onMessage);
			socket.removeEventListener('close', onClose);
			if (error) reject(error);
			else resolve();
		};
		const onMessage = (event: MessageEvent) => {
			if (typeof event.data !== 'string') return;
			try {
				const data = JSON.parse(event.data);
				if (data.type !== 'chat') return;
				if (data.error) finish(new Error(String(data.error)));
				else if (data.chat_id === chatId) finish();
			} catch {
				// Terminal output is not a control message.
			}
		};
		const onClose = () => finish(new Error('Terminal disconnected before joining the chat'));
		const timeout = setTimeout(
			() => finish(new Error('Terminal did not confirm the chat update')),
			10000
		);
		socket.addEventListener('message', onMessage);
		socket.addEventListener('close', onClose);
		try {
			socket.send(JSON.stringify({ type: 'chat', chat_id: chatId }));
		} catch (error) {
			finish(error instanceof Error ? error : new Error(String(error)));
		}
	});
}

export function openMachineSocket(
	target: MachineTarget,
	path: string,
	onOpen?: (socket: WebSocket) => void,
	resume?: { resume: true; cursor: number; flow_control?: true; process_info?: true }
) {
	const url = new URL(`${target.baseUrl.replace(/\/$/, '')}${path}`, location.href);
	url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
	const socket = new WebSocket(url);
	socket.binaryType = 'arraybuffer';
	socket.onopen = () => {
		const token = target.key.trim();
		socket.send(
			JSON.stringify({
				...resume,
				type: 'auth',
				...(target.context.userId ? { instance_user_id: target.context.userId } : {}),
				...(target.context.modelId ? { model_id: target.context.modelId } : {}),
				...(token && { token }),
				chat_id: target.context.chatId ?? ''
			})
		);
		if (!token) {
			cookieSockets.add(socket);
			socket.addEventListener('close', () => cookieSockets.delete(socket), { once: true });
		}
		onOpen?.(socket);
	};
	return socket;
}

// Streams use the same response bodies as their HTTP endpoints.
export function readTerminalStream<T>(
	target: MachineTarget,
	path: () => string,
	onData: (data: T) => void | Promise<void>,
	onError: (message: string) => void,
	onUnavailable?: () => void
) {
	let stopped = false;
	let received = false;
	let socket: WebSocket | undefined;
	let retry: ReturnType<typeof setTimeout>;
	let delay = 1000;
	let pending = Promise.resolve();
	const connect = async () => {
		// Apply all received output before constructing the reconnect cursor.
		await pending;
		if (stopped) return;
		socket = openMachineSocket(target, path());
		socket.onmessage = (event) => {
			pending = pending
				.then(async () => {
					if (stopped) return;
					const data = JSON.parse(event.data);
					received = true;
					await onData(data);
					delay = 1000;
					onError('');
				})
				.catch(() => onError('Live updates unavailable'));
		};
		socket.onclose = async (event) => {
			await pending;
			if (stopped) return;
			if (
				await reconnectOnExpiredToken(
					event,
					() => !stopped,
					() => void connect(),
					() => onError('Live updates unavailable')
				)
			)
				return;
			if (
				!received &&
				onUnavailable &&
				![4001, 4003, TOKEN_EXPIRED_CLOSE_CODE].includes(event.code)
			) {
				stopped = true;
				onUnavailable();
				return;
			}
			if (event.code !== 1000) onError('Live updates unavailable');
			if (event.code === 1000 || (event.code >= 4000 && event.code < 5000)) return;
			retry = setTimeout(connect, delay);
			delay = Math.min(delay * 2, 30000);
		};
	};
	void connect();
	return () => {
		stopped = true;
		clearTimeout(retry);
		if (socket) {
			socket.onopen = socket.onmessage = socket.onclose = null;
			socket.close();
		}
	};
}
