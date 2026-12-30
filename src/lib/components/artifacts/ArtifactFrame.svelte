<script context="module" lang="ts">
	const SANDBOX = 'allow-scripts allow-forms allow-modals';
	const OPEN_SANDBOX = `${SANDBOX} allow-downloads allow-popups`;

	// The same artifact may show in several places at once, all on one connection. Only the last to close leaves.
	const frames = new Map<string, number>();

	// The app's fonts (app.css), read once for every page: a sandboxed page can't fetch them itself.
	let fonts: Promise<{ family: string; data: ArrayBuffer }[]> | null = null;
	const loadFonts = () =>
		(fonts ??= Promise.all(
			['Inter', 'Vazirmatn'].map(async (family) => {
				const res = await fetch(`/assets/fonts/${family}-Variable.ttf`);
				if (!res.ok) throw new Error(`Could not load ${family}`);
				return { family, data: await res.arrayBuffer() };
			})
		).catch((error) => {
			fonts = null;
			throw error;
		}));
</script>

<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, onMount } from 'svelte';
	import { v4 as uuidv4 } from 'uuid';

	import { settings, socket } from '$lib/stores';
	import {
		callArtifactTool,
		getArtifactState,
		updateArtifactPreview,
		updateArtifactState,
		viewArtifact,
		type Artifact,
		type ArtifactView
	} from '$lib/apis/artifacts';
	import { updateUserSettings } from '$lib/apis/users';
	import { toast } from 'svelte-sonner';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';

	export let artifact: Artifact;
	/** An earlier version to look at. It shows the saved data but can't change it or call tools. */
	export let versionId: string | null = null;
	/** Shown as a widget on Home: its compact page, without questions of its own. */
	export let widget = false;
	/** Shown among other things, as on a canvas: the full page, which doesn't ask to use tools by itself. */
	export let embedded = false;
	/** A widget was clicked where it has nothing to use. */
	export let onOpen: () => void = () => {};
	/** The page's tools are known, so it can be asked about. */
	export let onReady: () => void = () => {};

	const i18n: typeof i18nType = getContext('i18n');
	// Changes this page sent come back to it from the server; it already has them.
	const clientId = uuidv4();

	let frame: HTMLIFrameElement;
	let view: ArtifactView | null = null;
	let error = '';
	let port: MessagePort | null = null;
	let state: Record<string, unknown> = {};
	let closed = false;
	let approving: Promise<boolean> | null = null;
	// The version the page is being drawn for; none once it called a tool.
	let picturing: string | null = null;
	let called = false;

	const getContextOfPage = () => ({
		font: getComputedStyle(document.documentElement).fontFamily,
		fontSize: getComputedStyle(document.documentElement).fontSize,
		theme: document.documentElement.classList.contains('dark') ? 'dark' : 'light',
		language: $i18n.language,
		...(widget && { widget: 'true' })
	});
	$: hasWidgetPage = !!artifact.data.files?.some((file) => file.path === 'widget.html');

	// The page has no origin of its own and runs inside this wrapper. A page's policy can't stop it from
	// navigating itself, which would carry what it read to another site; the frame around it can.
	const wrap = (view: ArtifactView) => {
		const escape = (text: string) => text.replace(/&/g, '&amp;').replace(/"/g, '&quot;');
		const base = new URL(view.path, window.location.href).href;
		const page = widget && hasWidgetPage ? 'widget.html' : '';
		const csp = view.closed
			? `default-src 'none'; style-src 'unsafe-inline'; frame-src ${new URL('..', base).href}`
			: "script-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'";
		return `<!doctype html><meta http-equiv="Content-Security-Policy" content="${escape(
			csp
		)}"><style>html,body{margin:0;height:100%}iframe{display:block;width:100%;height:100%;border:0}</style><iframe title="${escape(
			artifact.title
		)}" src="${escape(
			`${base}${page}?${new URLSearchParams(getContextOfPage())}`
		)}" sandbox="${view.closed ? SANDBOX : OPEN_SANDBOX}" referrerpolicy="no-referrer" allow="fullscreen"></iframe>`;
	};

	let opening = 0;
	const load = async (id: string | null) => {
		const current = ++opening;
		error = '';
		try {
			const next = await viewArtifact(getAccessToken(), artifact.id, id ?? undefined);
			if (closed || current !== opening) return;
			answer?.(false);
			approving = null;
			picturing = null;
			called = false;
			port?.close();
			port = null;
			state = next.state;
			view = next;
			const approvedId = $settings?.artifactTools?.[artifact.id];
			if (!id && next.approved !== (approvedId === next.version_id))
				settings.set({
					...$settings,
					artifactTools: {
						...$settings?.artifactTools,
						[artifact.id]: next.approved ? next.version_id : undefined
					}
				});
			onReady();
		} catch (e) {
			view = null;
			error = `${e}`;
		}
	};
	// The live page opens again when its files or tools change, and stays as it is through a rename.
	$: shown = versionId ?? JSON.stringify(artifact.data);
	const open = (_shown: string) => load(versionId);
	$: open(shown);

	// Asking: one question at a time, each waiting for the one before it.

	let showQuestion = false;
	let question: { title: string; tools?: ArtifactView['tools']; text?: string } | null = null;
	let answer: ((accepted: boolean) => void) | null = null;
	let asking: Promise<unknown> = Promise.resolve();

	const ask = (next: NonNullable<typeof question>): Promise<boolean> => {
		const asked = asking.then(
			() =>
				new Promise<boolean>((resolve) => {
					if (closed) return resolve(false);
					question = next;
					answer = (accepted) => {
						answer = null;
						showQuestion = false;
						resolve(accepted);
					};
					showQuestion = true;
				})
		);
		asking = asked;
		return asked;
	};

	const isApproved = (view: ArtifactView) =>
		view.approved || $settings?.artifactTools?.[artifact.id] === view.version_id;

	const approve = (view: ArtifactView) =>
		(approving ??= (async () => {
			const accepted = await ask({
				title: $i18n.t('Let this artifact use your tools?'),
				tools: view.tools
			});
			if (accepted) {
				// The server refuses calls until this is saved, so the page counts as allowed only after it.
				const artifactTools = { ...$settings?.artifactTools, [artifact.id]: view.version_id };
				const saved = await updateUserSettings(getAccessToken(), { ui: { artifactTools } }).catch(
					() => null
				);
				if (!saved) {
					approving = null;
					toast.error($i18n.t('Failed to save settings'));
					return false;
				}
				settings.set({ ...$settings, artifactTools });
			}
			return accepted;
		})());

	/** Ask now about tools this person has not allowed yet, as when adding the widget. */
	export const allowTools = async () => {
		if (versionId || !view?.tools.length || isApproved(view)) return;
		approving = null;
		// A widget's calls have failed by now, so it starts over.
		if ((await approve(view)) && widget) await load(versionId);
	};

	const call = async (name: string, args: Record<string, unknown>) => {
		const tools = view?.tools ?? [];
		const tool = tools.find((tool) => tool.name === name);
		if (!view || !tool) throw new Error(`This artifact may not call "${name}".`);
		if (versionId) throw new Error('An earlier version cannot call tools.');
		if ((widget || embedded) && !isApproved(view))
			throw new Error('Open this artifact to allow its tools.');
		if (!isApproved(view) && !(await approve(view)))
			throw new Error('The tools of this artifact were not allowed.');
		if (
			!tool.read_only &&
			!(await ask({
				title: $i18n.t('Tool call'),
				text: `${name}\n${JSON.stringify(args, null, 2)}`
			}))
		)
			throw new Error('Tool call cancelled');
		// Everyone who can open the artifact sees its picture, so it must never show what a tool gave this person.
		called = true;
		return (await callArtifactTool(getAccessToken(), artifact.id, name, args)).result;
	};

	// Saving: in the order the page asked, so the last value it set is the one that stays.

	let saving: Promise<unknown> = Promise.resolve();
	const set = (key: string, value: unknown) => {
		const saved = saving.then(async () => {
			if (versionId) throw new Error('An earlier version cannot save.');
			await updateArtifactState(getAccessToken(), artifact.id, { [key]: value }, clientId);
			applyChanges({ [key]: value });
		});
		saving = saved.catch(() => {});
		return saved;
	};

	const applyChanges = (changes: Record<string, unknown>) => {
		state = Object.fromEntries(
			Object.entries({ ...state, ...changes }).filter(([, value]) => value !== null)
		);
	};

	const refreshState = async () => {
		try {
			state = await getArtifactState(getAccessToken(), artifact.id);
			port?.postMessage({ type: 'state', state });
		} catch (e) {
			console.error(e);
		}
	};

	// The list shows a picture of the page. A version without one gets it here, from someone who may edit it.
	// The list's tile (Artifacts.svelte) is 76 by 92, at up to three device pixels each.
	const requestPreview = () => {
		if (
			widget ||
			embedded ||
			versionId ||
			called ||
			!artifact.write_access ||
			artifact.meta?.preview?.version_id === artifact.version_id
		)
			return;
		picturing = artifact.version_id;
		port?.postMessage({ type: 'preview', width: 76 * 3, height: 92 * 3 });
	};

	const savePreview = async (image: unknown) => {
		const version = picturing;
		picturing = null;
		if (!version || called || !(image instanceof Blob)) return;
		await updateArtifactPreview(getAccessToken(), artifact.id, version, image).catch(console.error);
	};

	// Nothing outside can see into the page, so a picture of what is around it needs one from the page.
	let drawn: ((image: Blob | null) => void) | null = null;
	const requestPicture = () =>
		port?.postMessage({ type: 'preview', width: frame.clientWidth, height: frame.clientHeight });

	/** The page as it looks now, or null when it can't be drawn. */
	export const draw = () =>
		new Promise<Blob | null>((resolve) => {
			drawn?.(null);
			const timeout = setTimeout(() => drawn?.(null), 5000);
			drawn = (image) => {
				clearTimeout(timeout);
				drawn = null;
				resolve(image);
			};
			requestPicture();
		});

	const onPageMessage = async ({ data }: MessageEvent, from: MessagePort) => {
		const { id, type } = data ?? {};
		if (type === 'open') return onOpen();
		if (type === 'preview')
			return drawn
				? drawn(data.image instanceof Blob ? data.image : null)
				: savePreview(data.image);
		try {
			let value: unknown = null;
			if (type === 'set') await set(String(data.key), data.value);
			else if (type === 'call') value = await call(String(data.name), data.arguments ?? {});
			else return;
			from.postMessage({ type: 'result', id, value });
		} catch (e) {
			// The page showed the value before it was saved, so put back what is.
			if (type === 'set') await refreshState();
			from.postMessage({ type: 'result', id, error: e instanceof Error ? e.message : `${e}` });
		}
	};

	const onMessage = (event: MessageEvent) => {
		const page = frame?.contentWindow?.frames[0];
		if (
			!view ||
			!page ||
			event.source !== page ||
			event.data?.type !== 'artifact:connect' ||
			// Only the artifact's own page knows its address; one it went on to does not.
			!String(event.data.path).startsWith(view.path)
		)
			return;
		port?.close();
		const channel = new MessageChannel();
		port = channel.port1;
		port.onmessage = (message) => onPageMessage(message, channel.port1);
		page.postMessage({ type: 'artifact:connected', state }, '*', [channel.port2]);
		if (drawn) requestPicture();
		else requestPreview();
		loadFonts()
			.then((fonts) => channel.port1.postMessage({ type: 'fonts', fonts }))
			.catch(console.error);
	};

	const onEvent = (event: {
		data?: {
			type?: string;
			data?: { id?: string; changes?: Record<string, unknown>; client_id?: string | null };
		};
	}) => {
		const { type, data } = event?.data ?? {};
		if (type !== 'artifact:state:updated' || data?.id !== artifact.id || !data.changes) return;
		if (data.client_id === clientId) return;
		applyChanges(data.changes);
		port?.postMessage({ type: 'change', changes: data.changes });
	};

	const join = () => $socket?.emit('artifact:join', { artifact_id: artifact.id });
	const rejoin = () => {
		join();
		refreshState();
	};

	const themeObserver = new MutationObserver(() =>
		port?.postMessage({ type: 'context', context: getContextOfPage() })
	);

	onMount(() => {
		// Artifact pages must not reach the site that opened this tab, but imports still need it.
		const opener = window.opener;
		window.opener = null;
		window.opener = opener;
		window.addEventListener('message', onMessage);
		themeObserver.observe(document.documentElement, {
			attributes: true,
			attributeFilter: ['class', 'style']
		});
		$socket?.on('events', onEvent);
		$socket?.on('connect', rejoin);
		frames.set(artifact.id, (frames.get(artifact.id) ?? 0) + 1);
		join();
	});

	onDestroy(() => {
		closed = true;
		answer?.(false);
		drawn?.(null);
		port?.close();
		window.removeEventListener('message', onMessage);
		themeObserver.disconnect();
		$socket?.off('events', onEvent);
		$socket?.off('connect', rejoin);
		const left = (frames.get(artifact.id) ?? 1) - 1;
		if (left) frames.set(artifact.id, left);
		else {
			frames.delete(artifact.id);
			$socket?.emit('artifact:leave', { artifact_id: artifact.id });
		}
	});
</script>

{#if error}
	<div role="alert" class="p-4 text-sm text-base-500">{error}</div>
{:else if !view}
	<div class="flex h-full items-center justify-center"><Spinner className="size-5" /></div>
{:else}
	{#key view.path}
		<!-- Firefox blocks blob downloads inside a nested sandboxed frame. -->
		<iframe
			bind:this={frame}
			title={artifact.title}
			class="block border-0 {!widget
				? 'h-full w-full bg-base-0'
				: hasWidgetPage
					? 'h-full w-full'
					: 'h-[200%] w-[200%] origin-top-left scale-50 rounded-[2rem] bg-base-0 rtl:origin-top-right'}"
			style={widget ? 'color-scheme: light' : ''}
			sandbox={view.closed ? SANDBOX : undefined}
			srcdoc={wrap(view)}
			referrerpolicy="no-referrer"
			allow="fullscreen"
		></iframe>
	{/key}
{/if}

<ConfirmDialog
	bind:show={showQuestion}
	title={question?.title ?? ''}
	confirmLabel={question?.tools ? $i18n.t('Allow') : undefined}
	on:confirm={() => answer?.(true)}
	on:cancel={() => answer?.(false)}
>
	{#if question?.tools}
		<div class="space-y-2 text-sm text-base-500">
			{#if typeof $settings?.artifactTools?.[artifact.id] === 'string'}
				<p>{$i18n.t('This artifact has changed since you allowed it.')}</p>
			{/if}
			<p>{$i18n.t('It will use these as you, with your accounts:')}</p>
			<ul class="space-y-1">
				{#each question.tools as tool (tool.name)}
					<li class="flex items-baseline justify-between gap-3">
						<span class="min-w-0 break-all text-base-800 dark:text-base-200">{tool.name}</span>
						<span class="shrink-0 text-xs">
							{tool.read_only ? $i18n.t('Reads only') : $i18n.t('Asks every time')}
						</span>
					</li>
				{/each}
			</ul>
			{#if artifact.write_access}
				<p>
					{$i18n.t(
						'Everyone who can open this artifact can read what it saves, which can include results of these tools.'
					)}
				</p>
			{/if}
		</div>
	{:else}
		<pre class="text-sm break-words whitespace-pre-wrap">{question?.text ?? ''}</pre>
	{/if}
</ConfirmDialog>
