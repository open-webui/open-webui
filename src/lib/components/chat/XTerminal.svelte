<script lang="ts">
	import { getContext, onMount, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';
	import type { Terminal } from '@xterm/xterm';
	import type { FitAddon } from '@xterm/addon-fit';
	import { machineRequest, MachineRequestError, type MachineTarget } from '$lib/apis/machines';
	import {
		assignTerminalChat,
		openMachineSocket,
		reconnectOnExpiredToken
	} from '$lib/apis/machines/socket';
	import { mobile } from '$lib/stores';

	export let target: MachineTarget;

	export let overlay = false;
	export let active = true;
	export let readOnly = false;
	export let connected = false;
	export let connecting = false;
	export let onTitleChange: (title: string, process: string) => void = () => {};

	const i18n: any = getContext('i18n');
	let terminalEl: HTMLDivElement;
	let term: Terminal | null = null;
	let fitAddon: FitAddon;
	let ws: WebSocket | null = null;
	let resizeObserver: ResizeObserver;
	let themeObserver: MutationObserver;
	let pingInterval: ReturnType<typeof setInterval>;
	let destroyed = false;
	export let sessionId = '';
	export let initialCommand = '';
	export let onCommandSent: () => void = () => {};
	export let onUnavailable: (message: string, status?: number) => void = () => {};
	export let onReady: () => void = () => {};
	let bindingChat: Promise<void> | null = null;
	let finishConnection: (ready: boolean) => void;
	const connectionReady = new Promise<boolean>((resolve) => (finishConnection = resolve));
	let reportedActive: boolean | null = null;
	let cursor = 0;
	let outputEnd: number | null = null;
	let outputPending = Promise.resolve();
	let outputBatch = outputPending;
	let outputBatchBytes = 0;
	let reconnectTimer: ReturnType<typeof setTimeout>;
	let reconnectDelay = 1000;
	let reconnecting = false;
	let processName = '';

	export async function bindChat(id: string) {
		if (readOnly || destroyed || target.context.chatId === id) return;
		if (target.context.chatId) throw new Error('Terminal already belongs to another chat');
		if (!(await connectionReady) || !ws) throw new Error('Terminal is not connected');
		if (!bindingChat) {
			bindingChat = assignTerminalChat(ws, id)
				.then(() => {
					target.context.chatId = id;
				})
				.finally(() => {
					bindingChat = null;
				});
		}
		await bindingChat;
		if (target.context.chatId !== id) throw new Error('Terminal already belongs to another chat');
	}

	function reportActivity(visible: boolean) {
		if (readOnly || !connected || ws?.readyState !== WebSocket.OPEN) return;
		const isActive = visible && !document.hidden;
		if (reportedActive === isActive) return;
		ws.send(JSON.stringify({ type: 'activity', active: isActive }));
		reportedActive = isActive;
	}
	const reportVisibility = () => reportActivity(active);

	function disconnect() {
		finishConnection(false);
		connected = false;
		connecting = false;
		reportedActive = null;
		clearInterval(pingInterval);
	}

	export function write(output: string) {
		if (!term || destroyed) return;
		const following = term.buffer.active.viewportY >= term.buffer.active.baseY;
		term.write(output, () => {
			if (following) term?.scrollToBottom();
		});
	}

	function fit() {
		if (active && terminalEl?.clientWidth && terminalEl?.clientHeight) fitAddon?.fit();
	}

	// Keys a touch keyboard lacks.
	const touch = window.matchMedia('(pointer: coarse)').matches;
	const keys: {
		label: string;
		name?: string;
		value: string;
		arrow?: boolean;
		ctrl?: boolean;
		paste?: boolean;
	}[] = [
		{ label: 'Tab', value: '\t' },
		{ label: 'Esc', value: '\x1b' },
		{ label: 'Ctrl', value: '', ctrl: true },
		{ label: '^C', name: 'Interrupt', value: '\x03' },
		...(navigator.clipboard?.readText ? [{ label: 'Paste', value: '', paste: true }] : []),
		{ label: '↑', name: 'Up', value: 'A', arrow: true },
		{ label: '↓', name: 'Down', value: 'B', arrow: true },
		{ label: '←', name: 'Left', value: 'D', arrow: true },
		{ label: '→', name: 'Right', value: 'C', arrow: true },
		...['|', '~', '/', '-', '_'].map((value) => ({ label: value, value }))
	];
	let ctrlHeld = false;

	function withCtrl(char: string) {
		if (char === ' ') return '\0';
		if (char === '/') return '\x1f';
		const code = char.toUpperCase().charCodeAt(0);
		return code >= 64 && code <= 95 ? String.fromCharCode(code - 64) : char;
	}

	function pressKey(key: (typeof keys)[number]) {
		if (!term) return;
		if (key.paste) {
			ctrlHeld = false;
			navigator.clipboard
				.readText()
				.then((text) => {
					if (text) term?.paste(text);
				})
				.catch(() => {
					if (!destroyed) toast.error($i18n.t('Failed to read clipboard contents'));
				})
				.finally(() => {
					term?.focus();
				});
			return;
		}
		if (key.ctrl) {
			ctrlHeld = !ctrlHeld;
		} else if (key.arrow) {
			// Full-screen programs may ask for the other form of the arrow keys.
			const prefix = ctrlHeld
				? '\x1b[1;5'
				: term.modes.applicationCursorKeysMode
					? '\x1bO'
					: '\x1b[';
			ctrlHeld = false;
			term.input(prefix + key.value);
		} else {
			term.input(key.value);
		}
		term.focus();
	}

	function updateTheme() {
		if (!term) return;
		term.options.theme = document.documentElement.classList.contains('dark')
			? {
					background: '#00000000',
					foreground: '#c0c0c0',
					cursor: '#ffffff',
					cursorAccent: '#171717',
					selectionBackground: '#444444'
				}
			: {
					background: '#ffffff00',
					foreground: '#171717',
					cursor: '#171717',
					cursorAccent: '#ffffff',
					selectionBackground: '#bfdbfe'
				};
	}

	async function connect() {
		connecting = true;
		try {
			if (!sessionId) throw new Error('Session no longer available');
			await machineRequest(target, `/api/terminals/${encodeURIComponent(sessionId)}`);
			if (destroyed) return;
			ws = openMachineSocket(
				target,
				`/api/terminals/${encodeURIComponent(sessionId)}`,
				() => {
					if (destroyed) return;
					connected = true;
					reconnecting = false;
					finishConnection(true);
					connecting = false;
					reportActivity(active);
					fit();
					if (active && !touch && !$mobile) term?.focus();
					if (term) ws?.send(JSON.stringify({ type: 'resize', cols: term.cols, rows: term.rows }));
					if (initialCommand) {
						// Line breaks as Enter, the way xterm pastes them.
						ws?.send(new TextEncoder().encode(`${initialCommand.replace(/\r?\n/g, '\r')}\r`));
						initialCommand = '';
						onCommandSent();
					}
					pingInterval = setInterval(() => {
						if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'ping' }));
					}, 25000);
				},
				{ resume: true, cursor, flow_control: true, process_info: true }
			);
			const socket = ws;
			let flowControlled = false;
			let ackPending = false;
			ws.onmessage = (event) => {
				if (destroyed) return;
				if (typeof event.data === 'string') {
					try {
						const message = JSON.parse(event.data);
						if (message.type === 'chat') return;
						if (message.type === 'process') {
							if (typeof message.name === 'string') {
								// Apply process changes between output batches so old titles cannot overtake them.
								outputPending = outputBatch = outputPending.then(() => {
									if (destroyed) return;
									processName = message.name;
									onTitleChange(processName, processName);
								});
								outputBatchBytes = 0;
							}
							return;
						}
						if (message.type === 'flow_control') {
							flowControlled = true;
							return;
						}
						if (message.type === 'output') {
							outputEnd = message.end;
							if (message.truncated) write('\r\n[Earlier output is no longer available]\r\n');
							return;
						}
					} catch {
						/* Render non-JSON terminal output below. */
					}
				}
				if (event.data instanceof ArrayBuffer) {
					const data = new Uint8Array(event.data);
					const end = outputEnd;
					outputEnd = null;
					// Let xterm batch parsing instead of scheduling a timer for every chunk.
					outputPending = outputBatch.then(
						() =>
							new Promise<void>((resolve) => {
								if (!term || destroyed) {
									resolve();
									return;
								}
								term.write(data, () => {
									if (end !== null) cursor = end;
									if (flowControlled && end !== null && !ackPending) {
										ackPending = true;
										queueMicrotask(() => {
											ackPending = false;
											if (socket.readyState === WebSocket.OPEN)
												socket.send(JSON.stringify({ type: 'ack', cursor }));
										});
									}
									reconnectDelay = 1000;
									resolve();
								});
							})
					);
					outputBatchBytes += data.byteLength;
					if (outputBatchBytes >= 64 * 1024) {
						outputBatch = outputPending;
						outputBatchBytes = 0;
					}
				} else write(event.data);
			};
			ws.onclose = async (event) => {
				disconnect();
				await outputPending;
				if (destroyed) return;
				if (
					await reconnectOnExpiredToken(
						event,
						() => !destroyed,
						() => void connect(),
						() => {
							reconnecting = true;
						}
					)
				)
					return;
				if (event.code === 1000 || [4001, 4003, 4004, 4012].includes(event.code)) {
					reconnecting = false;
					const denied = [4001, 4003, 4012].includes(event.code);
					onUnavailable(
						denied ? 'Terminal access denied' : 'Session no longer available',
						denied ? 403 : 404
					);
					write(
						denied
							? '\r\n[Terminal access denied. Check your sign-in and permissions.]\r\n'
							: '\r\n[Session no longer available.]\r\n'
					);
					return;
				}
				reconnecting = true;
				reconnectTimer = setTimeout(() => void connect(), reconnectDelay);
				reconnectDelay = Math.min(reconnectDelay * 2, 10000);
			};
			ws.onerror = () => {
				if (destroyed) return;
				disconnect();
			};
		} catch (error) {
			if (destroyed) return;
			disconnect();
			onUnavailable(String(error), error instanceof MachineRequestError ? error.status : undefined);
			write(`\r\n\x1b[31m[${error}]\x1b[0m\r\n`);
		}
	}

	$: if (active && term) requestAnimationFrame(fit);
	$: if (connected) reportActivity(active);

	// xterm is only needed once a terminal is on screen, so it stays out of the boot bundle.
	const init = async () => {
		const [{ Terminal }, { FitAddon }, { WebLinksAddon }, { WebglAddon }] = await Promise.all([
			import('@xterm/xterm'),
			import('@xterm/addon-fit'),
			import('@xterm/addon-web-links'),
			import('@xterm/addon-webgl'),
			import('@xterm/xterm/css/xterm.css')
		]);
		if (destroyed) return;
		term = new Terminal({
			allowTransparency: true,
			cursorBlink: !readOnly,
			disableStdin: readOnly,
			fontSize: 13,
			fontFamily:
				"'JetBrains Mono', 'Fira Code', 'Cascadia Code', Menlo, Monaco, 'Courier New', monospace",
			minimumContrastRatio: 4.5,
			scrollback: 5000
		});
		term.onTitleChange((title) => onTitleChange(title.trim() || processName, processName));
		updateTheme();
		themeObserver = new MutationObserver(updateTheme);
		themeObserver.observe(document.documentElement, {
			attributes: true,
			attributeFilter: ['class']
		});
		fitAddon = new FitAddon();
		term.loadAddon(fitAddon);
		term.loadAddon(new WebLinksAddon());
		term.open(terminalEl);
		try {
			const webgl = new WebglAddon();
			webgl.onContextLoss(() => webgl.dispose());
			term.loadAddon(webgl);
		} catch {
			// Keep the default renderer when WebGL is unavailable.
		}
		resizeObserver = new ResizeObserver(fit);
		resizeObserver.observe(terminalEl);
		requestAnimationFrame(fit);
		onReady();
		if (!readOnly) {
			term.onData((data) => {
				if (ctrlHeld && data.length === 1) {
					ctrlHeld = false;
					data = withCtrl(data);
				}
				if (ws?.readyState === WebSocket.OPEN) ws.send(new TextEncoder().encode(data));
			});
			term.onBinary((data) => {
				if (ws?.readyState === WebSocket.OPEN)
					ws.send(Uint8Array.from(data, (char) => char.charCodeAt(0) & 0xff));
			});
			term.onResize(({ cols, rows }) => {
				if (active && ws?.readyState === WebSocket.OPEN)
					ws.send(JSON.stringify({ type: 'resize', cols, rows }));
			});
			connect();
		}
	};

	onMount(() => {
		document.addEventListener('visibilitychange', reportVisibility);
		void init();
	});

	onDestroy(() => {
		document.removeEventListener('visibilitychange', reportVisibility);
		destroyed = true;
		clearTimeout(reconnectTimer);
		disconnect();
		ws?.close();
		resizeObserver?.disconnect();
		themeObserver?.disconnect();
		term?.dispose();
		term = null;
	});
</script>

<div class="terminal-view flex h-full min-h-0 flex-col relative bg-transparent">
	{#if reconnecting}
		<div
			class="absolute top-1 right-2 z-10 rounded bg-base-0/90 px-2 py-1 text-xs text-base-600 dark:bg-base-900/90 dark:text-base-300"
			role="status"
		>
			Connection interrupted. Reconnecting to the same terminal…
		</div>
	{/if}
	<div class="relative flex-1 min-h-0">
		<div
			bind:this={terminalEl}
			class="absolute inset-0 pl-2 pr-0.5"
			class:pointer-events-none={overlay}
		></div>
	</div>
	{#if touch && !readOnly}
		<div
			data-swipe-no-gesture
			class="flex shrink-0 items-center gap-1 overflow-x-auto scrollbar-none px-2 pt-1 pb-[max(0.25rem,calc(env(safe-area-inset-bottom)/2))]"
			class:pointer-events-none={overlay}
		>
			{#each keys as key (key.label)}
				<!-- Keeps focus in the terminal, so the keyboard stays open. -->
				<button
					type="button"
					class="min-w-8 shrink-0 rounded-md px-2.5 py-1 font-mono text-xs transition {key.ctrl &&
					ctrlHeld
						? 'bg-base-900 text-base-0 dark:bg-base-100 dark:text-base-900'
						: 'bg-base-50 text-base-600 dark:bg-base-850 dark:text-base-300'}"
					aria-label={key.name}
					aria-pressed={key.ctrl ? ctrlHeld : undefined}
					on:mousedown|preventDefault
					on:click={() => pressKey(key)}>{key.paste ? $i18n.t('Paste') : key.label}</button
				>
			{/each}
		</div>
	{/if}
</div>

<style>
	.terminal-view :global(.xterm-viewport) {
		background-color: transparent;
	}
</style>
