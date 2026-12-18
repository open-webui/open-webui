<script>
	import {
		getAccessToken,
		hasSession,
		sessionRevision,
		clearAccessToken,
		expiresSoon,
		notifySignIn,
		renewBrowserSession,
		watchBrowserActivity,
		watchSession
	} from '$lib/stores/session';
	import { setTheme } from '$lib/utils/theme';
	import {
		playNotificationSound,
		setNotificationSoundEnabled,
		unlockNotificationAudio
	} from '$lib/utils/audio';
	import Modal from '$lib/components/common/Modal.svelte';
	import ConfirmIdentity from '$lib/components/auth/ConfirmIdentity.svelte';
	import { confirmation } from '$lib/apis/auths/reauth';
	import CommentsHost from '$lib/components/comments/CommentsHost.svelte';
	import { io } from 'socket.io-client';
	import { createPyodideWorker } from '$lib/pyodide/createPyodideWorker';
	import { toast } from 'svelte-sonner';
	import Toaster from '$lib/components/common/Toaster.svelte';

	import { onMount, tick, setContext, onDestroy } from 'svelte';
	import {
		config,
		user,
		models,
		settings,
		theme,
		WEBUI_NAME,
		WEBUI_VERSION,
		WEBUI_DEPLOYMENT_ID,
		mobile,
		socket,
		socketLost,
		chatId,
		tags,
		temporaryChat,
		openEmbeddedChatIds,
		isLastActiveTab,
		isApp,
		appInfo,
		channels,
		channelId,
		channelRequestQueues,
		pyodideWorker,
		desktopEvent
	} from '$lib/stores';
	import { refreshChatList, setChatTitle } from '$lib/stores/chatList';
	import { cachedChats, pendingChatRequest, requestChat } from '$lib/stores/chatCache';
	import { clearFolderStates } from '$lib/stores/folderStates';
	import { getFileContentById } from '$lib/apis/files';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { beforeNavigate } from '$app/navigation';
	import { updated } from '$app/state';

	import i18n, { initI18n, getLanguages, changeLanguage } from '$lib/i18n';

	import '../tailwind.css';
	import '../app.css';
	import 'tippy.js/dist/tippy.css';

	import { getBackendConfig, getModels, getVersion } from '$lib/apis';
	import { getSessionUser, updateUserTimezone, userSignOut } from '$lib/apis/auths';
	import { getAllTags } from '$lib/apis/chats';
	import { isTemporaryChatId } from '$lib/utils/chatId';
	import {
		addOpenAIConnection,
		removeOpenAIConnection,
		addMachineConnection,
		removeMachineConnection
	} from '$lib/utils/connections';

	import { COMMUNITY_ORIGINS, WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { bestMatchingLanguage, cleanText, getUserTimezone, removeAllDetails } from '$lib/utils';
	import { setTextScale } from '$lib/utils/text-scale';
	import { initializeTether, renewTetherSession } from '$lib/utils/tether';

	import NotificationToast from '$lib/components/NotificationToast.svelte';
	import SyncStatsModal from '$lib/components/chat/Settings/SyncStatsModal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import MfaManagement from '$lib/components/auth/MfaManagement.svelte';
	import { getOutputText } from '$lib/components/chat/Messages/structuredOutput';
	import { getUserSettings } from '$lib/apis/users';
	import { getChannelById, getChannels } from '$lib/apis/channels';
	import { shouldNotifyChannelMessage } from '$lib/utils/channelNotifications';

	const unregisterServiceWorkers = async () => {
		if ('serviceWorker' in navigator) {
			try {
				const registrations = await navigator.serviceWorker.getRegistrations();
				await Promise.all(registrations.map((r) => r.unregister()));
				return true;
			} catch (error) {
				console.error('Error unregistering service workers:', error);
				return false;
			}
		}
		return false;
	};

	// handle frontend updates (https://svelte.dev/docs/kit/configuration#version)
	beforeNavigate(async ({ willUnload, to }) => {
		if (updated.current && !mfaManagement && !willUnload && to?.url) {
			await unregisterServiceWorkers();
			location.href = to.url.href;
		}
	});

	// a lazily loaded chunk from the old build is gone after an update (https://vite.dev/guide/build#load-error-handling)
	window.addEventListener('vite:preloadError', async () => {
		if (!mfaManagement && (await updated.check())) {
			await unregisterServiceWorkers();
			location.reload();
		}
	});

	setContext('i18n', i18n);
	/** @type {import('$lib/components/auth/MfaManagement.svelte').MfaManagementFlow | null} */
	let mfaManagement = null;
	setContext(
		'showMfaManagement',
		/** @param {import('$lib/components/auth/MfaManagement.svelte').MfaManagementFlow} flow */
		(flow) => {
			clearReconnectTimer();
			mfaManagement = flow;
		}
	);

	/** @type {{ token: string, request: Promise<any> } | null} */
	let userSettingsRequest = null;
	// Used once, so a later app load gets fresh settings
	setContext(
		'getUserSettings',
		/** @param {string} token */
		(token) => {
			const request =
				userSettingsRequest?.token === token ? userSettingsRequest.request : getUserSettings(token);
			userSettingsRequest = null;
			return request;
		}
	);

	const bc = new BroadcastChannel('active-tab-channel');

	let loaded = false;
	let stopTether = () => {};
	let stopSession = () => {};
	let stopActivity = () => {};
	let tokenTimer = null;
	let isAuthRedirectInProgress = false;
	const originalFetch = window.fetch.bind(window);

	let showRefresh = false;

	let showSyncStatsModal = false;
	let syncStatsEventData = null;

	let heartbeatInterval = null;
	let disconnectToastTimer = null;
	/** @type {ReturnType<typeof setTimeout> | null} */
	let reconnectTimer = null;
	let reconnectGeneration = 0;
	let reconnecting = false;
	let disconnectWarningShown = false;
	let pageIsVisible = true;
	let pageWasHidden = false;
	let lastVisibleAt = Date.now();
	let disconnectReason = null;

	const BREAKPOINT = 768;
	const DISCONNECT_TOAST_DELAY_MS = 2000;
	const RECONNECT_RETRY_DELAY_MS = 5000;
	const RECENT_RESUME_GRACE_MS = 8000;
	const RESUME_DISCONNECT_REASONS = new Set(['ping timeout', 'transport close', 'transport error']);

	const clearDisconnectToastTimer = () => {
		if (disconnectToastTimer) {
			clearTimeout(disconnectToastTimer);
			disconnectToastTimer = null;
		}
	};

	const clearReconnectTimer = () => {
		reconnectGeneration++;
		reconnecting = false;
		if (reconnectTimer) {
			clearTimeout(reconnectTimer);
			reconnectTimer = null;
		}
	};

	const ensureDisconnectToast = () => {
		if (!disconnectWarningShown && !disconnectToastTimer) scheduleDisconnectToast();
	};

	const reconnect = async () => {
		clearReconnectTimer();
		const expected = reconnectGeneration;
		const sent = sessionRevision();
		const isCurrent = () =>
			expected === reconnectGeneration &&
			hasSession() &&
			!isAuthRedirectInProgress &&
			!mfaManagement;
		if (!isCurrent() || !$socket || $socket.active) return;
		reconnecting = true;
		try {
			const shouldRenew = expiresSoon() || (await isCurrentSessionUnauthorized(originalFetch));
			if (!isCurrent()) return;
			if (shouldRenew && sent === sessionRevision()) {
				const renewed = await renewSession(originalFetch, true);
				if (!isCurrent()) return;
				if (!renewed && sent === sessionRevision()) {
					await clearExpiredSession();
					return;
				}
			}
		} catch {
			if (!isCurrent()) return;
			if (sent === sessionRevision()) {
				reconnectTimer = setTimeout(reconnect, RECONNECT_RETRY_DELAY_MS * (0.5 + Math.random()));
				ensureDisconnectToast();
				return;
			}
		} finally {
			if (expected === reconnectGeneration) reconnecting = false;
		}
		// Reconnecting while signing out reloads the open page without access.
		if (!isCurrent() || !$socket) return;
		if (!$socket.active) $socket.connect();
		if (!$socket.connected) ensureDisconnectToast();
	};

	const recentlyResumed = () =>
		pageWasHidden && Date.now() - lastVisibleAt < RECENT_RESUME_GRACE_MS;

	const isLikelyResumeDisconnect = (reason) => {
		return (!pageIsVisible || recentlyResumed()) && RESUME_DISCONNECT_REASONS.has(reason);
	};

	const scheduleDisconnectToast = () => {
		clearDisconnectToastTimer();

		const resumeDelay = isLikelyResumeDisconnect(disconnectReason)
			? Math.max(RECENT_RESUME_GRACE_MS - (Date.now() - lastVisibleAt), 0)
			: 0;

		disconnectToastTimer = setTimeout(() => {
			disconnectToastTimer = null;

			if (
				(!$socket?.active && !reconnectTimer) ||
				$socket?.connected ||
				!pageIsVisible ||
				isLikelyResumeDisconnect(disconnectReason)
			) {
				return;
			}

			disconnectWarningShown = true;
			toast.warning($i18n.t('Connection lost. Reconnecting...'));
		}, resumeDelay + DISCONNECT_TOAST_DELAY_MS);
	};

	const setupSocket = async (enableWebsocket) => {
		const _socket = io(`${WEBUI_BASE_URL}` || undefined, {
			autoConnect: false,
			reconnection: true,
			reconnectionDelay: 1000,
			reconnectionDelayMax: 5000,
			randomizationFactor: 0.5,
			path: '/ws/socket.io',
			transports: enableWebsocket ? ['websocket', 'polling'] : ['polling', 'websocket'],
			extraHeaders: { 'X-WebUI-Client': 'browser' },
			auth: (cb) => cb(getAccessToken() ? { token: getAccessToken() } : {})
		});
		await socket.set(_socket);

		_socket.on('connect_error', (err) => {
			console.log('connect_error', err);
			socketLost.set(true);
		});

		if (enableWebsocket) {
			// Start the next attempt with the other transport; polling upgrades back to WebSocket when it can
			_socket.on('connect_error', () => {
				_socket.io.opts.transports.reverse();
			});

			// Polling needs sticky sessions, so every new connection tries WebSocket first
			_socket.io.on('close', () => {
				_socket.io.opts.transports = ['websocket', 'polling'];
			});
		}

		_socket.on('connect', async () => {
			console.log('connected', _socket.id);

			// Cancel any pending disconnect toast if we reconnected quickly
			clearDisconnectToastTimer();
			clearReconnectTimer();

			socketLost.set(false);
			// Only show "Reconnected" if the user actually saw the disconnect warning
			if (disconnectWarningShown) {
				toast.success($i18n.t('Reconnected'));
			}
			disconnectWarningShown = false;
			disconnectReason = null;

			const res = await getVersion(getAccessToken());

			const deploymentId = res?.deployment_id ?? null;
			const version = res?.version ?? null;

			if (version !== null || deploymentId !== null) {
				if (
					!mfaManagement &&
					(($WEBUI_VERSION !== null && version !== $WEBUI_VERSION) ||
						($WEBUI_DEPLOYMENT_ID !== null && deploymentId !== $WEBUI_DEPLOYMENT_ID))
				) {
					await unregisterServiceWorkers();
					location.href = location.href;
					return;
				}
			}

			clearInterval(heartbeatInterval);
			heartbeatInterval = setInterval(
				() => {
					if (_socket.connected) {
						console.log('Sending heartbeat');
						_socket.emit('heartbeat', {});
					}
				},
				($config?.features?.websocket_heartbeat_interval ?? 30) * 1000
			);

			if (deploymentId !== null) {
				WEBUI_DEPLOYMENT_ID.set(deploymentId);
			}

			if (version !== null) {
				WEBUI_VERSION.set(version);
				window.WEBUI_VERSION = version;
			}

			console.log('version', version);
		});

		_socket.on('reconnect_attempt', (attempt) => {
			console.log('reconnect_attempt', attempt);
		});

		_socket.on('reconnect_failed', () => {
			console.log('reconnect_failed');
		});

		_socket.on('disconnect', (reason, details) => {
			console.log(`Socket ${_socket.id} disconnected due to ${reason}`);
			socketLost.set(true);
			disconnectReason = reason;
			disconnectWarningShown = false;

			// Delay visible warnings while mobile browsers resume suspended tabs.
			if (isLikelyResumeDisconnect(reason)) {
				clearDisconnectToastTimer();
			} else {
				scheduleDisconnectToast();
			}

			if (heartbeatInterval) {
				clearInterval(heartbeatInterval);
				heartbeatInterval = null;
			}

			if (reason === 'io server disconnect') {
				reconnect();
			}

			if (details) {
				console.log('Additional details:', details);
			}
		});
	};

	/**
	 * Get or create the persistent Pyodide worker.
	 * The worker persists across executions so the virtual FS (IDBFS) is preserved.
	 */
	const getOrCreateWorker = () => {
		let worker = $pyodideWorker;
		if (!worker) {
			worker = createPyodideWorker();
			pyodideWorker.set(worker);
		}
		return worker;
	};

	const executePythonAsWorker = async (id, code, cb, files = []) => {
		let result = null;
		let stdout = null;
		let stderr = null;

		let executing = true;
		let packages = [
			/\bimport\s+requests\b|\bfrom\s+requests\b/.test(code) ? 'requests' : null,
			/\bimport\s+bs4\b|\bfrom\s+bs4\b/.test(code) ? 'beautifulsoup4' : null,
			/\bimport\s+numpy\b|\bfrom\s+numpy\b/.test(code) ? 'numpy' : null,
			/\bimport\s+pandas\b|\bfrom\s+pandas\b/.test(code) ? 'pandas' : null,
			/\bimport\s+matplotlib\b|\bfrom\s+matplotlib\b/.test(code) ? 'matplotlib' : null,
			/\bimport\s+seaborn\b|\bfrom\s+seaborn\b/.test(code) ? 'seaborn' : null,
			/\bimport\s+sklearn\b|\bfrom\s+sklearn\b/.test(code) ? 'scikit-learn' : null,
			/\bimport\s+scipy\b|\bfrom\s+scipy\b/.test(code) ? 'scipy' : null,
			/\bimport\s+re\b|\bfrom\s+re\b/.test(code) ? 'regex' : null,
			/\bimport\s+seaborn\b|\bfrom\s+seaborn\b/.test(code) ? 'seaborn' : null,
			/\bimport\s+sympy\b|\bfrom\s+sympy\b/.test(code) ? 'sympy' : null,
			/\bimport\s+tiktoken\b|\bfrom\s+tiktoken\b/.test(code) ? 'tiktoken' : null,
			/\bimport\s+pytz\b|\bfrom\s+pytz\b/.test(code) ? 'pytz' : null,
			/\bimport\s+openpyxl\b|\bfrom\s+openpyxl\b/.test(code) ? 'openpyxl' : null,
			/\.(read|to)_excel\(|\.Excel(Writer|File)\(/.test(code) ? 'openpyxl' : null,
			/\bimport\s+pptx\b|\bfrom\s+pptx\b/.test(code) ? 'python-pptx' : null,
			/\bimport\s+docx\b|\bfrom\s+docx\b/.test(code) ? 'python-docx' : null
		].filter(Boolean);

		const worker = getOrCreateWorker();

		// Fetch file content from the server and prepare for the worker
		let filePayloads = [];
		if (files && files.length > 0) {
			for (const file of files) {
				try {
					const fileId = file?.id;
					const fileName = file?.filename || file?.name || 'file';
					if (fileId) {
						const content = await getFileContentById(fileId);
						if (content) {
							filePayloads.push({ name: fileName, data: content });
						}
					}
				} catch (e) {
					console.error('Failed to fetch file for Pyodide:', e);
				}
			}
		}

		worker.postMessage({
			type: 'execute',
			id: id,
			code: code,
			packages: packages,
			files: filePayloads.length > 0 ? filePayloads : undefined
		});

		// Timeout for this specific execution (not the worker itself)
		let timeoutId = setTimeout(() => {
			if (executing) {
				executing = false;
				stderr = 'Execution Time Limit Exceeded';

				// Terminate and recreate the worker on timeout
				worker.terminate();
				pyodideWorker.set(null);

				if (cb) {
					cb(
						JSON.parse(
							JSON.stringify(
								{
									stdout: stdout,
									stderr: stderr,
									result: result
								},
								(_key, value) => (typeof value === 'bigint' ? value.toString() : value)
							)
						)
					);
				}
			}
		}, 60000);

		// Use addEventListener so multiple concurrent executions don't clobber each other
		const onMessage = (event) => {
			const { id: eventId, ...data } = event.data;
			// Only handle responses for this execution ID
			if (eventId !== id) return;
			// Ignore FS responses (they use a type field)
			if (data.type && data.type.startsWith('fs:')) return;

			console.log('pyodideWorker.onmessage', event);
			clearTimeout(timeoutId);
			worker.removeEventListener('message', onMessage);
			worker.removeEventListener('error', onError);

			data['stdout'] && (stdout = data['stdout']);
			data['stderr'] && (stderr = data['stderr']);
			data['result'] && (result = data['result']);

			if (cb) {
				cb(
					JSON.parse(
						JSON.stringify(
							{
								stdout: stdout,
								stderr: stderr,
								result: result
							},
							(_key, value) => (typeof value === 'bigint' ? value.toString() : value)
						)
					)
				);
			}

			executing = false;
		};

		const onError = (event) => {
			console.log('pyodideWorker.onerror', event);
			clearTimeout(timeoutId);
			worker.removeEventListener('message', onMessage);
			worker.removeEventListener('error', onError);

			if (cb) {
				cb(
					JSON.parse(
						JSON.stringify(
							{
								stdout: stdout,
								stderr: stderr,
								result: result
							},
							(_key, value) => (typeof value === 'bigint' ? value.toString() : value)
						)
					)
				);
			}
			executing = false;
		};

		worker.addEventListener('message', onMessage);
		worker.addEventListener('error', onError);
	};

	const notify = (title, options, path) => {
		const userId = $user?.id;
		if (window.tether) return;
		if (typeof Notification === 'undefined' || Notification.permission !== 'granted') return;
		if (!userId) return;
		let notification;
		try {
			notification = new Notification(title, options);
		} catch {
			// Chrome on Android throws here; it only allows notifications from a service worker.
			return;
		}
		notification.onclick = async () => {
			notification.close();
			if ($user?.id !== userId) return;
			try {
				window.focus();
				if ($user?.id === userId) await goto(path);
			} catch (error) {
				console.error('Could not open notification', error);
			}
		};
	};

	const chatEventHandler = async (event, cb) => {
		if (event.shared) return;
		const chat = $page.url.pathname.includes(`/c/${event.chat_id}`);

		// Skip events from temporary chats that are not the current chat.
		// This prevents notifications from being sent to other tabs/devices
		// for privacy, since temporary chats are not meant to be persisted or visible elsewhere.
		const isTemporaryChat = isTemporaryChatId(event.chat_id);
		if (isTemporaryChat && event.chat_id !== $chatId && !$openEmbeddedChatIds.has(event.chat_id)) {
			return;
		}

		const type = event?.data?.type ?? null;
		const data = event?.data?.data ?? null;

		// Calendar alerts are not chat-scoped, handle before chat_id checks
		if (type === 'calendar:alert' && data) {
			const timeStr =
				data.minutes_until <= 0
					? $i18n.t('Starting now')
					: data.minutes_until === 1
						? $i18n.t('Starting in 1 minute')
						: $i18n.t('Starting in {{count}} minutes', { count: data.minutes_until });

			toast.custom(NotificationToast, {
				componentProps: {
					onClick: () => {
						goto('/calendar');
					},
					title: data.title,
					content: timeStr
				},
				duration: 30000,
				unstyled: true
			});

			if ($isLastActiveTab) {
				if ($settings?.notificationEnabled ?? false) {
					notify(
						`${data.title} / Open WebUI`,
						{
							body: timeStr,
							// LICENSE covers this Open WebUI notification identifier.
							// Do not alter, remove, obscure, or replace it except as LICENSE permits:
							// https://docs.openwebui.com/license.
							icon: `${WEBUI_BASE_URL}/static/favicon.png`
						},
						'/calendar'
					);
				}
			}
			return;
		}

		// Session-targeted RPC calls (code execution)
		// must ALWAYS be processed regardless of active chat or tab visibility,
		// because the backend's sio.call blocks waiting for our callback response.
		if (data?.session_id === $socket.id) {
			if (type === 'execute:python') {
				console.log('execute:python', data);
				executePythonAsWorker(data.id, data.code, cb, data.files || []);
				return;
			}
			if (type === 'canvas:screenshot') {
				const board = document.querySelector(`[data-canvas-id="${CSS.escape(data.id)}"]`);
				// Without a picture the server draws one. A page in the background lays nothing out.
				if (document.visibilityState === 'visible' && board?.checkVisibility()) {
					board.dispatchEvent(
						new CustomEvent('screenshot', { detail: { ids: data.ids, answer: cb } })
					);
				} else {
					cb(null);
				}
				return;
			}
		}

		// Only these events act below. Stream chunks return here, before the
		// focus check and checkVisibility(), which forces a style recalculation.
		if (
			event?.internal ||
			!((type === 'chat:completion' && data?.done) || type === 'chat:title' || type === 'chat:tags')
		) {
			return;
		}

		let isInBackground = document.visibilityState !== 'visible';
		if (window.tether?.isFocused) {
			isInBackground = !(await window.tether.isFocused().catch(() => false));
		} else if (window.electronAPI) {
			const res = await window.electronAPI.send({
				type: 'window:isFocused'
			});
			if (typeof res?.isFocused === 'boolean') {
				isInBackground = !res.isFocused;
			}
		}

		await tick();
		const isVisible = !!document
			.querySelector(`[data-chat-id="${CSS.escape(event.chat_id)}"]`)
			?.checkVisibility();
		if ((!isVisible && !$temporaryChat) || isInBackground) {
			if (type === 'chat:completion') {
				const { done, content, output, title, has_upcoming_reply } = data;
				const displayTitle = title || $i18n.t('New Chat');
				const contentPreview = cleanText(removeAllDetails(getOutputText(output) || content || ''));

				// Another reply follows, e.g. once a subagent reports back.
				if (done && !has_upcoming_reply) {
					if (
						($settings?.notificationSound ?? true) &&
						($settings?.notificationSoundAlways ?? false) &&
						$isLastActiveTab
					) {
						void playNotificationSound($settings?.notificationSoundType);
					}

					if ($isLastActiveTab) {
						if ($settings?.notificationEnabled ?? false) {
							notify(
								`${displayTitle} / Open WebUI`,
								{
									body: contentPreview,
									// LICENSE covers this Open WebUI notification identifier.
									// Do not alter, remove, obscure, or replace it except as LICENSE permits:
									// https://docs.openwebui.com/license.
									icon: `${WEBUI_BASE_URL}/static/favicon.png`
								},
								`/c/${event.chat_id}`
							);
						}
					}

					toast.custom(NotificationToast, {
						componentProps: {
							onClick: () => {
								goto(`/c/${event.chat_id}`);
							},
							content: contentPreview,
							title: displayTitle,
							playSound: !($settings?.notificationSoundAlways ?? false)
						},
						duration: 15000,
						unstyled: true
					});
				}
			} else if (type === 'chat:title') {
				setChatTitle(event.chat_id, data);
				await refreshChatList(getAccessToken());
			} else if (type === 'chat:tags') {
				tags.set(await getAllTags(getAccessToken()));
			}
		}
	};

	const channelEventHandler = async (event) => {
		console.log('channelEventHandler', event);
		if (event.data?.type === 'channel:mute') {
			channels.update((items) =>
				items.map((item) =>
					item.id === event.channel_id
						? { ...item, is_channel_muted: event.data.data.is_channel_muted }
						: item
				)
			);
			return;
		}
		if (event.data?.type === 'typing' || event.data?.type === 'message:response:completion') {
			return;
		}

		// handle channel created event
		if (event.data?.type === 'channel:created') {
			const res = await getChannels(getAccessToken()).catch(async (error) => {
				return null;
			});

			if (res) {
				await channels.set(
					res.sort(
						(a, b) =>
							['', null, 'group', 'dm'].indexOf(a.type) - ['', null, 'group', 'dm'].indexOf(b.type)
					)
				);
			}

			return;
		}

		// check url path
		const channel = $page.url.pathname.includes(`/channels/${event.channel_id}`);

		let isInBackground = document.visibilityState !== 'visible';
		if (window.tether?.isFocused) {
			isInBackground = !(await window.tether.isFocused().catch(() => false));
		} else if (window.electronAPI) {
			const res = await window.electronAPI.send({
				type: 'window:isFocused'
			});
			if (typeof res?.isFocused === 'boolean') {
				isInBackground = !res.isFocused;
			}
		}

		if ((!channel || isInBackground) && event?.user?.id !== $user?.id) {
			await tick();
			const type = event?.data?.type ?? null;
			const data = event?.data?.data ?? null;

			if ($channels) {
				if ($channels.find((ch) => ch.id === event.channel_id) && $channelId !== event.channel_id) {
					channels.set(
						$channels.map((ch) => {
							if (ch.id === event.channel_id) {
								if (type === 'message') {
									return {
										...ch,
										unread_count: (ch.unread_count ?? 0) + 1,
										last_message_at: event.created_at
									};
								}
							}
							return ch;
						})
					);
				} else {
					const res = await getChannels(getAccessToken()).catch(async (error) => {
						return null;
					});

					if (res) {
						await channels.set(
							res.sort(
								(a, b) =>
									['', null, 'group', 'dm'].indexOf(a.type) -
									['', null, 'group', 'dm'].indexOf(b.type)
							)
						);
					}
				}
			}

			if (type === 'message') {
				const preference =
					$channels?.find((item) => item.id === event.channel_id) ??
					(await getChannelById(getAccessToken(), event.channel_id).catch(() => null));
				if (
					!preference ||
					!shouldNotifyChannelMessage(
						preference.is_channel_muted ?? false,
						data?.content ?? '',
						$user?.id ?? ''
					)
				) {
					return;
				}
				const title = `${data?.user?.name}${event?.channel?.type !== 'dm' ? ` (#${event?.channel?.name})` : ''}`;
				const content = data?.content?.replace(
					/<([@#])([^|>\s]+)(?:\|([^>]*))?>/g,
					(_, trigger, id, label) => trigger + (label || id)
				);

				if ($isLastActiveTab) {
					if ($settings?.notificationEnabled ?? false) {
						// LICENSE covers this Open WebUI notification identifier.
						// Do not alter, remove, obscure, or replace it except as LICENSE permits:
						// https://docs.openwebui.com/license.
						notify(
							`${title} / Open WebUI`,
							{
								body: content,
								icon: `${WEBUI_API_BASE_URL}/users/${data?.user?.id}/profile/image`
							},
							`/channels/${event.channel_id}${data?.parent_id ? `?thread=${data.parent_id}` : ''}`
						);
					}
				}

				toast.custom(NotificationToast, {
					componentProps: {
						onClick: () => {
							goto(
								`/channels/${event.channel_id}${data?.parent_id ? `?thread=${data.parent_id}` : ''}`
							);
						},
						content,
						title: `${title}`
					},
					duration: 15000,
					unstyled: true
				});
			}
		}
	};

	const resolveFetchUrl = (input) => {
		if (input instanceof Request) {
			return new URL(input.url, window.location.origin);
		}

		return new URL(input, window.location.origin);
	};

	const resolveFetchHeaders = (input, init) => {
		if (init?.headers) {
			return new Headers(init.headers);
		}

		if (input instanceof Request) {
			return new Headers(input.headers);
		}

		return new Headers();
	};

	const isBackendFetch = (input) => {
		try {
			const url = resolveFetchUrl(input);
			return (
				url.origin === location.origin &&
				/^\/(api|ollama|openai)\//.test(url.pathname) &&
				!url.pathname.startsWith('/api/v1/auths/sessions/refresh') &&
				!url.pathname.endsWith('/auths/signout')
			);
		} catch {
			return false;
		}
	};

	const clearExpiredSession = async () => {
		if (isAuthRedirectInProgress || !hasSession()) {
			return;
		}

		isAuthRedirectInProgress = true;
		clearReconnectTimer();
		if (tokenTimer) {
			clearInterval(tokenTimer);
			tokenTimer = null;
		}
		// Await sign-out so it cannot clear the state of the new OAuth login
		await userSignOut().catch((error) => {
			console.error('Error signing out expired session:', error);
		});
		user.set(undefined);
		toast.error($i18n.t('Session expired. Please sign in again.'));
		isAuthRedirectInProgress = false;
	};

	/** @param {typeof fetch} originalFetch */
	const isCurrentSessionUnauthorized = async (originalFetch) => {
		const token = getAccessToken();
		return originalFetch(`${WEBUI_API_BASE_URL}/auths/`, {
			headers: token ? { Authorization: `Bearer ${token}` } : {},
			credentials: token ? 'omit' : 'same-origin'
		}).then((res) => {
			if (!res.ok && res.status !== 401) throw new Error(`Session check failed (${res.status})`);
			return res.status === 401;
		});
	};

	/** @param {typeof fetch} originalFetch */
	const renewSession = async (originalFetch, force = false) => {
		if (getAccessToken()) return renewTetherSession(force);
		const session = await renewBrowserSession(originalFetch, $socket);
		if (!session) return false;
		if ($user) {
			user.update((current) => current && { ...current, ...session });
		}
		return true;
	};

	const checkTokenExpiry = async () => {
		if (!expiresSoon() || isAuthRedirectInProgress) return;
		try {
			if (!(await renewSession(window.fetch))) await clearExpiredSession();
		} catch {
			// A temporary network failure is not a sign-out. The next timer tick retries.
		}
	};

	const desktopEventHandler = async (event) => {
		// Events that don't require auth
		if (event.type === 'page:reload') {
			location.reload();
			return;
		}
		if (event.type === 'page:navigate' && event.data?.path) {
			await goto(event.data.path);
			return;
		}
		if (event.type === 'call') {
			desktopEvent.set({ type: 'call' });
			await goto('/');
			return;
		}
		if (event.type === 'theme:update' && event.data?.theme) {
			setTheme(event.data.theme);
			return;
		}
		if (event.type === 'models:refresh') {
			const token = getAccessToken();
			if (hasSession()) {
				models.set(await getModels(token));
			}
			return;
		}

		const token = getAccessToken();
		if (!hasSession()) return;

		// Only admins can modify system-level connections
		if ($user?.role !== 'admin') return;

		try {
			if (event.type === 'connections:terminal') {
				if (event.data.action === 'add') {
					await addMachineConnection(token, {
						url: event.data.url,
						key: event.data.key,
						name: 'Local Open Terminal'
					});
				} else if (event.data.action === 'remove') {
					await removeMachineConnection(token, event.data.url);
				}
			} else if (event.type === 'connections:openai') {
				if (event.data.action === 'add') {
					await addOpenAIConnection(token, {
						url: event.data.url,
						key: event.data.key,
						config: event.data.config
					});
				} else if (event.data.action === 'remove') {
					await removeOpenAIConnection(token, event.data.url);
				}
			}
		} catch (e) {
			console.error('Desktop connection update failed:', e);
		}
	};

	const windowMessageEventHandler = async (event) => {
		if (!COMMUNITY_ORIGINS.includes(event.origin)) {
			return;
		}

		if (event.data === 'export:stats' || event.data?.type === 'export:stats') {
			syncStatsEventData = event.data;
			showSyncStatsModal = true;
		}
	};

	onMount(async () => {
		stopSession = watchSession();
		stopTether = await initializeTether(originalFetch);
		const params = new URLSearchParams(location.search);
		const fromOAuth = location.pathname === '/auth' && params.get('oauth') === '1';
		const signingOut =
			location.pathname === '/auth' &&
			(params.get('state') === 'logout' || params.has('mfa') || params.has('pending'));
		if (!signingOut && !hasSession()) {
			try {
				const restored = await renewBrowserSession(originalFetch);
				if (restored && fromOAuth) notifySignIn();
			} catch (error) {
				console.error('Could not restore session', error);
			}
		}

		window.fetch = async (input, init) => {
			if (!hasSession() || !isBackendFetch(input)) return originalFetch(input, init);
			const headers = resolveFetchHeaders(input, init);
			const authorization = headers.get('authorization');
			// Leave explicitly supplied provider credentials and API keys alone.
			if (authorization && authorization !== `Bearer ${getAccessToken()}`)
				return originalFetch(input, init);
			if (expiresSoon()) await checkTokenExpiry();
			if (!hasSession()) return new Response(null, { status: 401 });
			const send = () => {
				const token = getAccessToken();
				if (!token) return originalFetch(input, init);
				headers.set('Authorization', `Bearer ${token}`);
				// Tether uses a bearer for identity. Only confirmation requests
				// and the protected actions also need the HttpOnly step-up cookie.
				const confirmationRequest =
					init?.credentials === 'same-origin' &&
					/^\/api\/v1\/(auths\/(reauth(\/options)?|api_key|admin\/config|sessions\/[^/]+\/(authorize|login))|users\/[^/]+\/api_key\/rotate)$/.test(
						resolveFetchUrl(input).pathname
					);
				return originalFetch(input, {
					...init,
					headers,
					credentials: confirmationRequest ? 'same-origin' : 'omit'
				});
			};
			const sent = sessionRevision();
			const response = await send();
			if (response.status !== 401 || !hasSession()) return response;
			if (
				sent === sessionRevision() &&
				(await isCurrentSessionUnauthorized(originalFetch).catch(() => false))
			) {
				try {
					if (sent === sessionRevision() && !(await renewSession(originalFetch, true))) {
						await clearExpiredSession();
					}
				} catch {
					return response;
				}
			}
			// Never replay a mutation or a consumed request body.
			const method = init?.method ?? (input instanceof Request ? input.method : 'GET');
			if (hasSession() && sent !== sessionRevision() && ['GET', 'HEAD'].includes(method)) {
				return send();
			}
			return response;
		};

		window.addEventListener('message', windowMessageEventHandler);

		let touchstartY = 0;

		function isNavOrDescendant(el) {
			const nav = document.querySelector('nav'); // change selector if needed
			return nav && (el === nav || nav.contains(el));
		}

		const detachNavTouchListeners = () => {
			document.removeEventListener('touchmove', touchmoveHandler);
			document.removeEventListener('touchend', touchendHandler);
			document.removeEventListener('touchcancel', touchendHandler);
		};

		const touchstartHandler = (e) => {
			if (showRefresh) showRefresh = false;
			detachNavTouchListeners();
			if (e.touches.length !== 1 || !isNavOrDescendant(e.target)) return;
			touchstartY = e.touches[0].clientY;
			document.addEventListener('touchmove', touchmoveHandler, { passive: false });
			document.addEventListener('touchend', touchendHandler);
			document.addEventListener('touchcancel', touchendHandler);
		};

		const touchmoveHandler = (e) => {
			if (!isNavOrDescendant(e.target)) return;
			const touchY = e.touches[0].clientY;
			const touchDiff = touchY - touchstartY;
			if (touchDiff > 50 && window.scrollY === 0) {
				showRefresh = true;
				e.preventDefault();
			}
		};

		const touchendHandler = (e) => {
			detachNavTouchListeners();
			if (showRefresh) {
				showRefresh = false;
				if (e.type === 'touchend') location.reload();
			}
		};

		document.addEventListener('touchstart', touchstartHandler, { passive: true });

		if (typeof window !== 'undefined') {
			if (window.applyTheme) {
				window.applyTheme();
			}
		}

		if (window?.electronAPI) {
			const info = await window.electronAPI.send({
				type: 'app:info'
			});

			if (info) {
				isApp.set(true);
				appInfo.set(info);

				const data = await window.electronAPI.send({
					type: 'app:data'
				});

				if (data) {
					appData.set(data);
				}
			}

			// Listen for desktop service lifecycle events (scalable protocol)
			if (window.electronAPI.onEvent) {
				window.electronAPI.onEvent(desktopEventHandler);
			}
		}

		// Listen for messages on the BroadcastChannel
		bc.onmessage = (event) => {
			if (event.data === 'active') {
				isLastActiveTab.set(false); // Another tab became active
			}
		};

		// Set yourself as the last active tab when this tab is focused
		const handlePageHidden = () => {
			pageIsVisible = false;
			pageWasHidden = true;
			clearDisconnectToastTimer();
		};

		const handlePageVisible = () => {
			pageIsVisible = true;
			lastVisibleAt = Date.now();

			isLastActiveTab.set(true); // This tab is now the active tab
			bc.postMessage('active'); // Notify other tabs that this tab is active

			// Check token expiry when the tab becomes active
			checkTokenExpiry();

			if ($socket && !$socket.connected) {
				scheduleDisconnectToast();
			}
		};

		const handleVisibilityChange = () => {
			if (document.visibilityState === 'visible') {
				handlePageVisible();
			} else {
				handlePageHidden();
			}
		};

		// Add event listener for visibility state changes
		document.addEventListener('visibilitychange', handleVisibilityChange);
		window.addEventListener('pagehide', handlePageHidden);
		window.addEventListener('pageshow', handlePageVisible);

		// Call visibility change handler initially to set state on load
		handleVisibilityChange();

		theme.set(localStorage.theme);

		mobile.set(window.innerWidth < BREAKPOINT);

		const onResize = () => {
			if (window.innerWidth < BREAKPOINT) {
				mobile.set(true);
			} else {
				mobile.set(false);
			}
		};
		window.addEventListener('resize', onResize);

		let queueUserId = $user?.id;
		const unsubscribeQueueUser = user.subscribe(async (value) => {
			if (queueUserId !== value?.id) {
				clearFolderStates();
				cachedChats.clear();
				pendingChatRequest.set(null);
				userSettingsRequest = null;
				channelRequestQueues.set({});
				queueUserId = value?.id;
			}
			if (value) {
				$socket?.off('events', chatEventHandler);
				$socket?.off('events:channel', channelEventHandler);

				$socket?.on('events', chatEventHandler);
				$socket?.on('events:channel', channelEventHandler);

				if (
					$socket &&
					!$socket.active &&
					hasSession() &&
					!isAuthRedirectInProgress &&
					!mfaManagement &&
					!reconnecting
				) {
					if (reconnectTimer) {
						reconnect();
					} else {
						$socket.connect();
					}
				}

				// Set up the token expiry check
				if (tokenTimer) {
					clearInterval(tokenTimer);
				}
				tokenTimer = setInterval(checkTokenExpiry, 15000);
			} else {
				clearReconnectTimer();
				$socket?.disconnect();
				clearDisconnectToastTimer();
				disconnectWarningShown = false;
				$socket?.off('events', chatEventHandler);
				$socket?.off('events:channel', channelEventHandler);
			}
		});

		/** @param {BeforeUnloadEvent} event */
		const beforeUnloadHandler = (event) => {
			if (Object.values($channelRequestQueues).some((queue) => queue.length)) {
				event.preventDefault();
				event.returnValue = '';
			}
		};
		window.addEventListener('beforeunload', beforeUnloadHandler);

		const token = getAccessToken();
		const sessionUserRequest = hasSession() ? getSessionUser(token) : null;
		// The app is drawn once settings are in, so they load beside the config and translations.
		sessionUserRequest
			?.then((sessionUser) => {
				if (
					hasSession() &&
					$page.route.id?.startsWith('/(app)') &&
					['user', 'admin'].includes(sessionUser?.role)
				) {
					// These belong to this user, so setting the user below keeps them.
					queueUserId = sessionUser.id;
					const request = getUserSettings(token);
					request.catch(() => {});
					userSettingsRequest = { token, request };
					if ($page.route.id === '/(app)/c/[id]' && $page.params.id)
						void requestChat($page.params.id);
				}
			})
			.catch(() => {});

		let backendConfig = null;
		try {
			backendConfig = await getBackendConfig(getAccessToken());
			console.log('Backend config:', backendConfig);
		} catch (error) {
			if (error?.authRedirect) {
				// Forward-auth proxy is redirecting to an external login page.
				// Full-page navigation lets the browser follow the redirect natively.
				window.location.href = '/';
				return;
			}
			console.error('Error loading backend config:', error);
		}
		// Initialize i18n even if we didn't get a backend config,
		// so `/error` can show something that's not `undefined`.

		await initI18n(backendConfig?.default_locale, backendConfig?.i18n ?? {});
		if (!localStorage.locale) {
			const languages = await getLanguages();
			const browserLanguages = navigator.languages
				? navigator.languages
				: [navigator.language || navigator.userLanguage];
			const lang = backendConfig?.default_locale
				? backendConfig.default_locale
				: bestMatchingLanguage(languages, browserLanguages, 'en-US');
			await changeLanguage(lang);
		}

		if (backendConfig) {
			// Save Backend Status to Store
			await config.set(backendConfig);
			// LICENSE covers this Open WebUI branding surface, including name, logo,
			// visual, textual, symbolic identifiers, metadata, and surrounding UI.
			// Do not alter, remove, obscure, or replace it except as LICENSE permits:
			// https://docs.openwebui.com/license.
			await WEBUI_NAME.set(backendConfig.name);

			if ($config) {
				stopActivity = watchBrowserActivity($config.features?.browser_session_idle_timeout ?? -1);
				await setupSocket($config.features?.enable_websocket ?? true);

				if (sessionUserRequest) {
					// Get Session User Info
					const sessionUser = await sessionUserRequest.catch((error) => {
						toast.error(`${error}`);
						return null;
					});

					if (sessionUser) {
						await user.set(sessionUser);

						// Keep user timezone in sync on every app load/refresh
						const timezone = getUserTimezone();
						if (timezone) {
							updateUserTimezone(getAccessToken(), timezone);
						}
					} else {
						clearAccessToken(false);
						await user.set(undefined);
					}
				}
			}
		} else {
			// Redirect to /error when Backend Not Detected
			await goto(`/error`);
		}

		await tick();

		document.getElementById('splash-screen')?.remove();
		loaded = true;

		// Auto-show SyncStatsModal when opened with ?sync=true (from community)
		if (
			(window.opener ?? false) &&
			$page.url.searchParams.get('sync') === 'true' &&
			($config?.features?.enable_community_sharing ?? false)
		) {
			showSyncStatsModal = true;
		}

		return () => {
			window.removeEventListener('resize', onResize);
			window.removeEventListener('message', windowMessageEventHandler);
			document.removeEventListener('touchstart', touchstartHandler);
			detachNavTouchListeners();
			document.removeEventListener('visibilitychange', handleVisibilityChange);
			window.removeEventListener('pagehide', handlePageHidden);
			window.removeEventListener('pageshow', handlePageVisible);
			window.removeEventListener('beforeunload', beforeUnloadHandler);
			unsubscribeQueueUser();
		};
	});

	$: if (typeof document !== 'undefined') {
		document.documentElement.classList.toggle(
			'high-contrast',
			$settings?.highContrastMode ?? false
		);

		const viewport = document.querySelector('meta[name="viewport"]');
		if (viewport) {
			viewport.content = viewport.content.replace(
				/maximum-scale=[\d.]+/,
				`maximum-scale=${$settings?.highContrastMode ? 5 : 1}`
			);
		}
	}

	$: if (typeof window !== 'undefined')
		setNotificationSoundEnabled($settings?.notificationSound ?? true);

	const unlockNotificationSound = () => {
		if ($settings?.notificationSound ?? true) void unlockNotificationAudio();
	};

	onDestroy(() => {
		clearReconnectTimer();
		stopTether();
		stopSession();
		stopActivity();
		bc.close();
	});
</script>

<svelte:window on:click={unlockNotificationSound} on:keydown={unlockNotificationSound} />

<svelte:head>
	<!-- LICENSE covers this Open WebUI branding surface, including name, logo,
	visual, textual, symbolic identifiers, metadata, and surrounding UI.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
	<title>{$WEBUI_NAME}</title>
	<link crossorigin="anonymous" rel="icon" href="{WEBUI_BASE_URL}/static/favicon.png" />

	<meta name="apple-mobile-web-app-title" content={$WEBUI_NAME} />
	<meta name="description" content={$WEBUI_NAME} />
	<link
		rel="search"
		type="application/opensearchdescription+xml"
		title={$WEBUI_NAME}
		href="/opensearch.xml"
		crossorigin="use-credentials"
	/>
</svelte:head>

<a
	href="#main-content"
	class="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:start-2 focus:z-[9999] focus:rounded-lg focus:bg-base-0 focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-base-900 focus:shadow-lg dark:focus:bg-base-800 dark:focus:text-base-100"
>
	{$i18n.t('Skip to main content')}
</a>

{#if showRefresh}
	<div class=" py-5">
		<Spinner className="size-5" />
	</div>
{/if}

{#if loaded}
	<div class="flex h-dvh w-full overflow-hidden">
		<div class="min-w-0 flex-1">
			{#if mfaManagement}
				<MfaManagement
					flow={mfaManagement}
					onClose={() => {
						mfaManagement = null;
						reconnect();
					}}
				/>
			{:else}
				<slot />
			{/if}
		</div>
		<CommentsHost />
		{#if $confirmation?.action === 'key' || $confirmation?.action === 'settings'}
			<Modal
				size="sm"
				className="bg-base-0 dark:bg-base-900 rounded-2xl sm:max-w-[22rem]"
				onRequestClose={() => $confirmation?.finish(false)}
				ariaLabel={$i18n.t('Confirm your identity')}
			>
				<div class="p-4">
					<ConfirmIdentity />
				</div>
			</Modal>
		{/if}
	</div>
{/if}

{#if $config?.features.enable_community_sharing}
	<SyncStatsModal bind:show={showSyncStatsModal} eventData={syncStatsEventData} />
{/if}

<div id="sr-announcer" class="sr-only" aria-live="polite" aria-atomic="true"></div>

<div aria-live="polite">
	<Toaster />
</div>
