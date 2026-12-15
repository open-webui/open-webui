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
			font: params.get('font') ?? '',
			fontSize: params.get('fontSize') ?? ''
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

	// The app's own font, always, and never bold: it passes the name here and the files once connected, as a sandboxed page can't
	// fetch them. Only code keeps its own.
	const applyFont = () => {
		const { font, fontSize } = window.openwebui.context;
		// rem follows the app's text size setting.
		if (fontSize) document.documentElement.style.fontSize = fontSize;
		if (font) document.documentElement.style.setProperty('--owui-font', font);
	};
	applyFont();
	const fontStyle = document.createElement('style');
	fontStyle.textContent = `
		:root{font-family:var(--owui-font,system-ui,sans-serif)!important}
		body,body :not(code,pre,kbd,samp,code *,pre *){font-family:inherit!important}
		*,::before,::after{font-weight:400!important}`;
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
			:where(body){padding:.5rem .625rem;font-size:.75rem;line-height:1.4;color:var(--owui-text);cursor:pointer}
			:where(h1,h2,h3,h4,p,ul,ol){margin:0;padding:0;font-size:inherit;list-style:none}
			:where(h1,h2,h3,small){font-size:.6875rem;color:var(--owui-muted)}
			:where(button,input,select){font:inherit;color:inherit;border:0;border-radius:99px;padding:.1875rem .5625rem;background:var(--owui-surface)}
			:where(button){cursor:pointer}`;
		document.head.prepend(style);
	} else {
		// A full page starts out looking like the app. The column is a margin, so a page that sets margin: 0 is full width.
		const style = document.createElement('style');
		style.textContent = `
			:root{--owui-background:#fff;--owui-surface:#f6f6f6;--owui-text:#262626;--owui-muted:#8f8f8f;--owui-border:#f0f0f0;--owui-track:#e3e3e3;--owui-accent:#4c8dff;--owui-green:#22a06b;--owui-amber:#e5a000;--owui-red:#e5484d}
			:root[data-owui-tone=dark]{--owui-background:#171717;--owui-surface:#202020;--owui-text:#e5e5e5;--owui-muted:#7d7d7d;--owui-border:#232323;--owui-track:#333}
			:where(html){color-scheme:light}
			:where(html[data-owui-tone=dark]){color-scheme:dark}
			:where(*){box-sizing:border-box}
			:where(body){margin:2rem max(1.25rem,calc((100% - 37.5rem)/2));background:var(--owui-background);font-size:.8125rem;line-height:1.45;color:var(--owui-text)}
			:where(html[data-owui-own-background] body){background:none}
			:where(h1){font-size:1rem;line-height:1.3;margin:0 0 .625rem}
			:where(h2,h3,h4,label,small,figcaption,th){font-size:.6875rem;color:var(--owui-muted)}
			:where(h2,h3,h4){margin:1.25rem 0 .125rem}
			:where(p){margin:.25rem 0}
			:where(a){color:inherit;text-decoration-color:var(--owui-track);text-underline-offset:.1875rem}
			:where(hr){border:0;border-top:1px solid var(--owui-border);margin:1.25rem 0}
			:where(img){max-width:100%}
			:where(ul,ol){margin:.25rem 0;padding-inline-start:1.125rem}
			:where(input,select,textarea){min-width:0;font:inherit;color:inherit;border:0;padding:.25rem 0;background:transparent;outline:0;accent-color:var(--owui-text)}
			:where(label>input:not([type=checkbox],[type=radio]),label>select,label>textarea){display:block;width:100%;font-size:.8125rem;color:var(--owui-text)}
			:where(input,textarea)::placeholder{color:var(--owui-muted);opacity:.7}
			:where(button){font:inherit;color:var(--owui-muted);border:0;padding:.25rem 0;background:none;cursor:pointer;transition:color .15s}
			:where(button:hover,button[aria-pressed=true],button[aria-selected=true],button[aria-current]){color:var(--owui-text)}
			:where(button[type=submit]){flex:none;font-size:.75rem;color:var(--owui-background);background:var(--owui-text);border-radius:99px;padding:.25rem .75rem}
			:where(button[type=submit]:hover){color:var(--owui-background);opacity:.85}
			:where(button:disabled){opacity:.4;cursor:default}
			:where(:focus-visible:not(input:not([type=checkbox],[type=radio]),select,textarea)){outline:1.5px solid var(--owui-muted);outline-offset:.125rem;border-radius:.25rem}
			:where(input[type=checkbox]){appearance:none;flex:none;display:grid;place-content:center;width:.875rem;height:.875rem;margin:0;padding:0;border:1px solid var(--owui-muted);border-radius:.25rem;cursor:pointer}
			:where(input[type=checkbox]:checked){background:var(--owui-text);border-color:var(--owui-text)}
			:where(input[type=checkbox]:not([role=switch]):checked)::after{content:'';width:.25rem;height:.4375rem;margin-top:-.125rem;border:solid var(--owui-background);border-width:0 1.5px 1.5px 0;rotate:45deg}
			:where(input[role=switch]){width:1.625rem;height:.9375rem;justify-content:start;border:0;border-radius:.5rem;padding:.125rem;background:var(--owui-track)}
			:where(input[role=switch]:checked){justify-content:end;background:var(--owui-text)}
			:where(input[role=switch])::after{content:'';width:.6875rem;height:.6875rem;border-radius:.375rem;background:var(--owui-background)}
			:where(progress){appearance:none;display:block;width:100%;height:.1875rem;border:0;border-radius:.125rem;overflow:hidden;background:var(--owui-track)}
			:where(progress)::-webkit-progress-bar{background:var(--owui-track)}
			:where(progress)::-webkit-progress-value{background:var(--owui-text);border-radius:.125rem}
			:where(progress)::-moz-progress-bar{background:var(--owui-text)}
			:where(table){width:100%;border-collapse:collapse}
			:where(th,td){text-align:start;padding:.3125rem .75rem .3125rem 0}
			:where(:is(th,td):last-child){padding-inline-end:0}
			:where(tbody tr){border-top:1px solid var(--owui-border)}
			:where(code,pre){font:.75rem/1.5 ui-monospace,monospace}
			:where(pre){padding:.75rem .875rem;border-radius:.75rem;background:var(--owui-surface);overflow:auto}`;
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
