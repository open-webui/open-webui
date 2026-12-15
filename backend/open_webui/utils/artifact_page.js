// Added to the top of every HTML file of an artifact: window.openwebui, which reaches the app.
(() => {
	// The page sits in a wrapper frame inside the app.
	const app = parent.parent;
	const params = new URLSearchParams(location.search);
	const requests = new Map();
	const watchers = new Map();
	let state = {};
	let port;
	let sequence = 0;
	let resolveConnected;

	const connected =
		parent === window
			? Promise.reject(new Error('Open this artifact from Open WebUI to use its data.'))
			: new Promise((resolve) => (resolveConnected = resolve));
	connected.catch(() => {});

	const copy = (value) => (value === undefined ? null : structuredClone(value));

	const notify = (key) => {
		for (const callback of watchers.get(key) ?? []) {
			try {
				callback(copy(state[key]));
			} catch (error) {
				reportError(error);
			}
		}
	};

	const change = (changes) => {
		for (const [key, value] of Object.entries(changes)) {
			if (JSON.stringify(state[key] ?? null) === JSON.stringify(value ?? null)) continue;
			if (value === null) delete state[key];
			else state[key] = value;
			notify(key);
		}
	};

	const replaceState = (next) =>
		change({ ...Object.fromEntries(Object.keys(state).map((key) => [key, null])), ...next });

	const setContext = (context) => {
		window.openwebui.context = Object.freeze({ ...context });
		document.documentElement.dataset.theme = context.theme;
		window.dispatchEvent(new CustomEvent('openwebui:contextchange', { detail: context }));
	};

	const request = async (type, data) => {
		await connected;
		return new Promise((resolve, reject) => {
			const id = ++sequence;
			requests.set(id, { resolve, reject });
			port.postMessage({ type, id, ...data });
		});
	};

	window.openwebui = {
		context: Object.freeze({
			theme: params.get('theme') ?? 'light',
			language: params.get('language') ?? 'en'
		}),
		async get(key) {
			await connected;
			return copy(state[key]);
		},
		async set(key, value) {
			const saved = JSON.parse(JSON.stringify(value ?? null));
			await connected;
			change({ [key]: saved });
			await request('set', { key, value: saved });
		},
		watch(key, callback) {
			const callbacks = watchers.get(key) ?? new Set();
			watchers.set(key, callbacks.add(callback));
			connected.then(
				() => callbacks.has(callback) && callback(copy(state[key])),
				() => {}
			);
			return () => callbacks.delete(callback);
		},
		call(name, args = {}) {
			return request('call', { name, arguments: JSON.parse(JSON.stringify(args)) });
		}
	};
	document.documentElement.dataset.theme = window.openwebui.context.theme;

	const receive = ({ data }) => {
		if (data.type === 'result') {
			const pending = requests.get(data.id);
			requests.delete(data.id);
			if (data.error !== undefined) pending?.reject(new Error(data.error));
			else pending?.resolve(data.value);
		} else if (data.type === 'state') replaceState(data.state);
		else if (data.type === 'change') change(data.changes);
		else if (data.type === 'context') setContext(data.context);
	};

	const connect = (event) => {
		if (event.source !== app || event.data?.type !== 'artifact:connected' || !event.ports[0]) return;
		removeEventListener('message', connect);
		port = event.ports[0];
		port.onmessage = receive;
		state = event.data.state;
		resolveConnected();
	};

	if (parent !== window) {
		addEventListener('message', connect);
		app.postMessage({ type: 'artifact:connect', path: location.pathname }, '*');
	}
})();
