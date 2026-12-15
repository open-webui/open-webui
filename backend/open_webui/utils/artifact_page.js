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
		applyFont();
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
			language: params.get('language') ?? 'en',
			font: params.get('font') ?? ''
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

	// The app's own font, always: it passes the name here and the files once connected, as a sandboxed page can't
	// fetch them. Only code keeps its own.
	const applyFont = () => {
		const { font } = window.openwebui.context;
		if (font) document.documentElement.style.setProperty('--owui-font', font);
	};
	applyFont();
	const fontStyle = document.createElement('style');
	fontStyle.textContent = `
		:root{font-family:var(--owui-font,system-ui,sans-serif)!important}
		body,body :not(code,pre,kbd,samp,code *,pre *){font-family:inherit!important}`;
	document.head.prepend(fontStyle);
	const loadFonts = (fonts) =>
		fonts.forEach(({ family, data }) => document.fonts.add(new FontFace(family, data)));

	// A widget starts out looking like Home, as visualizations do. :where() lets any style of its own win.
	if (location.pathname.endsWith('/widget.html')) {
		const style = document.createElement('style');
		style.textContent = `
			:root{--owui-surface:#0000000d;--owui-text:#262626;--owui-muted:#8a8a8a;--owui-border:#ececec;--owui-track:#dedede;--owui-accent:#4c8dff;--owui-green:#22a06b;--owui-amber:#e5a000;--owui-red:#e5484d}
			:root[data-theme=dark]{--owui-surface:#ffffff14;--owui-text:#ededed;--owui-muted:#8f8f8f;--owui-border:#2b2b2b;--owui-track:#3a3a3a}
			:where(*){box-sizing:border-box}
			:where(html,body){height:100%;margin:0;overflow:hidden}
			:where(html,body){background:transparent}
			:where(body){display:flex;flex-direction:column;padding:8px 10px;font-size:13px;line-height:1.45;color:var(--owui-text);cursor:pointer}
			:where(h1,h2,h3,h4,p,ul,ol){margin:0;padding:0;font-size:inherit;font-weight:400;list-style:none}
			:where(header){display:flex;justify-content:space-between;gap:12px;margin-bottom:6px}
			:where(h1,h2,h3,header,small){font-size:12px;color:var(--owui-muted);white-space:nowrap}
			:where(strong){display:block;font-size:30px;font-weight:500;line-height:1.1;letter-spacing:-.02em}
			:where(footer){margin-top:auto;font-size:12px;color:var(--owui-muted)}
			:where(li){display:flex;align-items:center;gap:10px;height:28px}
			:where(li>span){flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
			:where(li>i){flex:none;width:7px;height:7px;border-radius:4px;background:var(--owui-accent)}
			:where(button,input,select){font:inherit;color:inherit;border:0;border-radius:8px;padding:4px 10px;background:var(--owui-surface)}
			:where(button){cursor:pointer}`;
		document.head.prepend(style);
	} else {
		// A full page starts out looking like the app. The column is a margin, so a page that sets margin: 0 is full width.
		const style = document.createElement('style');
		style.textContent = `
			:root{--owui-background:#fff;--owui-surface:#f5f5f5;--owui-text:#262626;--owui-muted:#737373;--owui-border:#e8e8e8;--owui-accent:#2563eb}
			:root[data-owui-tone=dark]{--owui-background:#171717;--owui-surface:#262626;--owui-text:#ededed;--owui-muted:#a3a3a3;--owui-border:#333;--owui-accent:#60a5fa}
			:where(html){color-scheme:light}
			:where(html[data-owui-own-background] body){background:none}
			:where(html[data-owui-tone=dark]){color-scheme:dark}
			:where(*){box-sizing:border-box}
			:where(body){margin:32px max(20px,calc((100% - 760px)/2));background:var(--owui-background);font-size:14px;line-height:1.55;color:var(--owui-text)}
			:where(h1,h2,h3,h4,th,strong,b){font-weight:500}
			:where(h1,h2,h3,h4){line-height:1.3;margin:1.6em 0 .5em}
			:where(h1){font-size:22px;margin-top:0}
			:where(h2){font-size:16px}
			:where(h3,h4){font-size:14px}
			:where(p){margin:.5em 0}
			:where(small,figcaption){font-size:12px;color:var(--owui-muted)}
			:where(a){color:var(--owui-accent);text-underline-offset:2px}
			:where(hr){border:0;border-top:1px solid var(--owui-border);margin:24px 0}
			:where(img){max-width:100%}
			:where(button,input,select,textarea){font:inherit;color:inherit;border:1px solid var(--owui-border);border-radius:8px;padding:5px 11px;background:transparent;accent-color:var(--owui-accent)}
			:where(button){cursor:pointer;background:var(--owui-surface);border-color:transparent}
			:where(button[type=submit]){background:var(--owui-text);color:var(--owui-background)}
			:where(button:hover){opacity:.85}
			:where(button:disabled){opacity:.4;cursor:default}
			:where(input,textarea)::placeholder{color:var(--owui-muted)}
			:where(:focus-visible){outline:2px solid var(--owui-accent);outline-offset:1px}
			:where(table){width:100%;border-collapse:collapse}
			:where(th,td){text-align:start;padding:8px 10px 8px 0;border-bottom:1px solid var(--owui-border)}
			:where(th){font-size:12px;color:var(--owui-muted)}
			:where(code,pre){font:12.5px/1.5 ui-monospace,monospace}
			:where(pre){padding:12px 14px;border-radius:10px;background:var(--owui-surface);overflow:auto}`;
		document.head.prepend(style);

		// The colors follow the background the page ends up with: one that only sets white must not get light text.
		const setTone = () => {
			const root = document.documentElement;
			const theme = root.dataset.theme;
			root.dataset.owuiTone = theme;
			if (!document.body) return;
			// Where the page colors <html> itself, ours must not cover it.
			const { backgroundColor: own, backgroundImage: image } = getComputedStyle(root);
			root.toggleAttribute('data-owui-own-background', own !== 'rgba(0, 0, 0, 0)' || image !== 'none');
			const backgrounds = [document.body, root].map((element) => getComputedStyle(element));
			if (backgrounds.some(({ backgroundImage }) => backgroundImage !== 'none')) {
				root.dataset.owuiTone = 'light';
				return;
			}
			const pen = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
			for (const { backgroundColor } of backgrounds) {
				pen.clearRect(0, 0, 1, 1);
				pen.fillStyle = backgroundColor;
				pen.fillRect(0, 0, 1, 1);
				const [red, green, blue, alpha] = pen.getImageData(0, 0, 1, 1).data;
				if (alpha < 128) continue;
				root.dataset.owuiTone = red * 0.3 + green * 0.59 + blue * 0.11 < 128 ? 'dark' : 'light';
				return;
			}
		};
		setTone();
		addEventListener('DOMContentLoaded', setTone);
		addEventListener('load', setTone);
		addEventListener('openwebui:contextchange', () => setTimeout(setTone));
	}

	const receive = ({ data }) => {
		if (data.type === 'result') {
			const pending = requests.get(data.id);
			requests.delete(data.id);
			if (data.error !== undefined) pending?.reject(new Error(data.error));
			else pending?.resolve(data.value);
		} else if (data.type === 'state') replaceState(data.state);
		else if (data.type === 'change') change(data.changes);
		else if (data.type === 'context') setContext(data.context);
		else if (data.type === 'fonts') loadFonts(data.fonts);
	};

	const connect = (event) => {
		if (event.source !== app || event.data?.type !== 'artifact:connected' || !event.ports[0]) return;
		removeEventListener('message', connect);
		port = event.ports[0];
		port.onmessage = receive;
		state = event.data.state;
		resolveConnected();
	};

	// On Home, a click on nothing in particular opens the artifact. The app can't see clicks in here.
	const onClick = (event) => {
		const isUsed = event
			.composedPath()
			.some((node) =>
				node.matches?.(
					'a, button, input, select, textarea, label, summary, video, audio, [role="button"], [contenteditable], [onclick]'
				)
			);
		if (event.isTrusted && !event.defaultPrevented && !isUsed) port?.postMessage({ type: 'open' });
	};

	if (parent !== window) {
		if (params.has('widget')) addEventListener('click', onClick);
		addEventListener('message', connect);
		app.postMessage({ type: 'artifact:connect', path: location.pathname }, '*');
	}
})();
