<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, onMount } from 'svelte';
	import { v4 as uuidv4 } from 'uuid';

	import { settings, socket } from '$lib/stores';
	import {
		callArtifactTool,
		getArtifactState,
		updateArtifactState,
		viewArtifact,
		type Artifact,
		type ArtifactView
	} from '$lib/apis/artifacts';
	import { updateUserSettings } from '$lib/apis/users';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';

	export let artifact: Artifact;
	/** An earlier version to look at. It shows the saved data but can't change it or call tools. */
	export let versionId: string | null = null;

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

	const getContextOfPage = () => ({
		theme: document.documentElement.classList.contains('dark') ? 'dark' : 'light',
		language: $i18n.language
	});

	// The page has no origin of its own and runs inside this wrapper. A page's policy can't stop it from
	// navigating itself, which would carry what it read to another site; the frame around it can.
	const wrap = (view: ArtifactView) => {
		const escape = (text: string) => text.replace(/&/g, '&amp;').replace(/"/g, '&quot;');
		const base = new URL(view.path, window.location.href).href;
		const csp = `default-src 'none'; style-src 'unsafe-inline'; frame-src ${base}`;
		return `<!doctype html>${
			view.closed ? `<meta http-equiv="Content-Security-Policy" content="${escape(csp)}">` : ''
		}<style>html,body{margin:0;height:100%}iframe{display:block;width:100%;height:100%;border:0}</style><iframe title="${escape(
			artifact.title
		)}" src="${escape(`${base}?${new URLSearchParams(getContextOfPage())}`)}" sandbox="${
			view.sandbox
		}" referrerpolicy="no-referrer" allow="fullscreen"></iframe>`;
	};

	let opening = 0;
	const load = async (id: string | null) => {
		const current = ++opening;
		error = '';
		try {
			const next = await viewArtifact(localStorage.token, artifact.id, id ?? undefined);
			if (closed || current !== opening) return;
			approving = null;
			port?.close();
			port = null;
			state = next.state;
			view = next;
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

	const isApproved = (name: string) =>
		($settings?.artifactTools?.[artifact.id] ?? []).includes(name);

	const approve = (tools: ArtifactView['tools']) =>
		(approving ??= (async () => {
			const accepted = await ask({ title: $i18n.t('Let this artifact use your tools?'), tools });
			if (accepted) {
				const artifactTools = {
					...$settings?.artifactTools,
					[artifact.id]: tools.map((tool) => tool.name)
				};
				settings.set({ ...$settings, artifactTools });
				await updateUserSettings(localStorage.token, { ui: { artifactTools } }).catch(
					console.error
				);
			}
			return accepted;
		})());

	const call = async (name: string, args: Record<string, unknown>) => {
		const tools = view?.tools ?? [];
		const tool = tools.find((tool) => tool.name === name);
		if (!tool) throw new Error(`This artifact may not call "${name}".`);
		if (versionId) throw new Error('An earlier version cannot call tools.');
		if (!isApproved(name) && !(await approve(tools)))
			throw new Error('The tools of this artifact were not allowed.');
		if (
			!tool.read_only &&
			!(await ask({
				title: $i18n.t('Tool call'),
				text: `${name}\n${JSON.stringify(args, null, 2)}`
			}))
		)
			throw new Error('Tool call cancelled');
		return (await callArtifactTool(localStorage.token, artifact.id, name, args)).result;
	};

	// Saving: in the order the page asked, so the last value it set is the one that stays.

	let saving: Promise<unknown> = Promise.resolve();
	const set = (key: string, value: unknown) => {
		const saved = saving.then(async () => {
			if (versionId) throw new Error('An earlier version cannot save.');
			await updateArtifactState(localStorage.token, artifact.id, { [key]: value }, clientId);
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
			state = await getArtifactState(localStorage.token, artifact.id);
			port?.postMessage({ type: 'state', state });
		} catch (e) {
			console.error(e);
		}
	};

	const onPageMessage = async ({ data }: MessageEvent, from: MessagePort) => {
		const { id, type } = data ?? {};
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
		window.addEventListener('message', onMessage);
		themeObserver.observe(document.documentElement, {
			attributes: true,
			attributeFilter: ['class']
		});
		$socket?.on('events', onEvent);
		$socket?.on('connect', rejoin);
		join();
	});

	onDestroy(() => {
		closed = true;
		answer?.(false);
		port?.close();
		window.removeEventListener('message', onMessage);
		themeObserver.disconnect();
		$socket?.off('events', onEvent);
		$socket?.off('connect', rejoin);
		$socket?.emit('artifact:leave', { artifact_id: artifact.id });
	});
</script>

{#if error}
	<div role="alert" class="p-4 text-sm text-base-500">{error}</div>
{:else if !view}
	<div class="flex h-full items-center justify-center"><Spinner className="size-5" /></div>
{:else}
	{#key view.path}
		<iframe
			bind:this={frame}
			title={artifact.title}
			class="block h-full w-full border-0 bg-base-0"
			sandbox={view.sandbox}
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
			<p>
				{$i18n.t(
					'{{name}} and anyone else who can edit this artifact can change what it does with the results.',
					{ name: artifact.user?.name ?? $i18n.t('Deleted User') }
				)}
			</p>
		</div>
	{:else}
		<pre class="text-sm break-words whitespace-pre-wrap">{question?.text ?? ''}</pre>
	{/if}
</ConfirmDialog>
