<script context="module" lang="ts">
	import type { CallToolResult, EmbeddedResource } from '@modelcontextprotocol/client';

	export type MCPAppEmbed = {
		type: 'mcp_app';
		server_id: string;
		tool_name: string;
		binding: string;
		arguments: Record<string, unknown>;
		result: CallToolResult;
	};
</script>

<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onDestroy, onMount } from 'svelte';
	import fileSaver from 'file-saver';
	import { AppBridge, PostMessageTransport } from '@modelcontextprotocol/ext-apps/app-bridge';
	import { WEBUI_API_BASE_URL, WEBUI_VERSION } from '$lib/constants';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import { injectCsp } from '$lib/utils/csp';
	import { getChatContext } from '$lib/components/chat/context';

	export let app: MCPAppEmbed;
	const { saveAs } = fileSaver;
	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	// Dynamic keys for i18next-parser.
	// $i18n.t('App communication failed')
	// $i18n.t('App did not initialize')
	const { submitPrompt } = getChatContext();
	const lifetime = new AbortController();
	let iframe: HTMLIFrameElement;
	let bridge: AppBridge | undefined;
	let initialized = false;
	let closing = false;
	let status = '';
	let link = '';
	let showConfirmation = false;
	let confirmationTitle = '';
	let confirmationText = '';
	let confirmCall: ((accept: boolean) => void) | undefined;
	let observer: ResizeObserver | undefined;
	let loadTimeout: ReturnType<typeof setTimeout>;

	async function rpc(method: string, params: object, signal?: AbortSignal) {
		if (closing) throw new Error('App closed');
		const response = await fetch(
			`${WEBUI_API_BASE_URL}/tools/id/${encodeURIComponent(`server:mcp:${app.server_id}`)}/mcp/app/rpc`,
			{
				method: 'POST',
				headers: {
					'Content-Type': 'application/json',
					...(getAccessToken() && { Authorization: `Bearer ${getAccessToken()}` })
				},
				body: JSON.stringify({ tool_name: app.tool_name, binding: app.binding, method, params }),
				signal: AbortSignal.any([
					lifetime.signal,
					AbortSignal.timeout(60000),
					...(signal ? [signal] : [])
				])
			}
		);
		if (!response.ok) {
			const error = await response.json().catch(() => null);
			throw new Error(
				typeof error?.detail === 'string' ? error.detail : `App request failed (${response.status})`
			);
		}
		return response.json();
	}

	function requestConfirmation(title: string, text: string, signal: AbortSignal): Promise<boolean> {
		return new Promise((resolve) => {
			if (confirmCall || closing || signal.aborted) return resolve(false);
			const abort = () => finish(false);
			const finish = (accept: boolean) => {
				signal.removeEventListener('abort', abort);
				showConfirmation = false;
				confirmCall = undefined;
				resolve(accept);
			};
			signal.addEventListener('abort', abort, { once: true });
			confirmationTitle = title;
			confirmationText = text;
			confirmCall = finish;
			showConfirmation = true;
		});
	}

	function openLink(url: string) {
		const parsed = new URL(url);
		if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password)
			throw new Error('Invalid link');
		link = parsed.href;
		window.open(link, '_blank', 'noopener,noreferrer');
	}

	function resourceName(uri: string) {
		const name = uri.split(/[?#]/)[0].split('/').pop() || 'download';
		try {
			return decodeURIComponent(name);
		} catch {
			return name;
		}
	}

	function saveResource(resource: EmbeddedResource['resource']) {
		const data =
			'blob' in resource
				? Uint8Array.from(atob(resource.blob), (c) => c.charCodeAt(0))
				: resource.text;
		saveAs(new Blob([data], { type: resource.mimeType }), resourceName(resource.uri));
	}

	async function start() {
		const resource = await rpc('ui/resource', {});
		if (closing) return;
		bridge = new AppBridge(
			null,
			{ name: 'Open WebUI', version: WEBUI_VERSION },
			{
				openLinks: {},
				downloadFile: {},
				message: { text: {} },
				serverTools: {},
				serverResources: {},
				sandbox: { csp: resource.ui.csp ?? {} }
			},
			{
				hostContext: {
					theme: document.documentElement.classList.contains('dark') ? 'dark' : 'light',
					platform: 'web',
					displayMode: 'inline',
					availableDisplayModes: ['inline'],
					locale: navigator.language,
					timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
					toolInfo: { tool: resource.tool },
					containerDimensions: { width: iframe.clientWidth, maxHeight: 10000 }
				}
			}
		);
		bridge.oncalltool = async ({ name, arguments: args }, extra) => {
			const signal = AbortSignal.any([
				lifetime.signal,
				extra.mcpReq.signal,
				AbortSignal.timeout(120000)
			]);
			const text = `${app.server_id}: ${name}\n${JSON.stringify(args ?? {}, null, 2)}`;
			if (!(await requestConfirmation($i18n.t('Tool call'), text, signal)))
				throw new Error('Tool call cancelled');
			return rpc('tools/call', { name, arguments: args ?? {} }, signal);
		};
		bridge.onreadresource = (params, extra) =>
			rpc('resources/read', { uri: params.uri }, extra.mcpReq.signal);
		bridge.onlistresources = (params, extra) =>
			rpc('resources/list', params?.cursor ? { cursor: params.cursor } : {}, extra.mcpReq.signal);
		bridge.onmessage = async ({ content }, extra) => {
			const text = content
				.flatMap((block) => (block.type === 'text' ? [block.text] : []))
				.join('\n\n');
			const signal = AbortSignal.any([lifetime.signal, extra.mcpReq.signal]);
			if (
				!text ||
				!submitPrompt ||
				!(await requestConfirmation($i18n.t('Confirm Prompt from Embed'), text, signal))
			)
				throw new Error('Message cancelled');
			submitPrompt(text);
			return {};
		};
		bridge.onopenlink = async ({ url }) => {
			openLink(url);
			return {};
		};
		bridge.ondownloadfile = async ({ contents }, extra) => {
			const signal = AbortSignal.any([lifetime.signal, extra.mcpReq.signal]);
			const text = contents
				.map((item) => (item.type === 'resource' ? resourceName(item.resource.uri) : item.uri))
				.join('\n');
			if (!text || !(await requestConfirmation($i18n.t('Download'), text, signal)))
				return { isError: true };
			for (const item of contents) {
				if (item.type === 'resource') {
					saveResource(item.resource);
				} else if (/^https?:/i.test(item.uri)) {
					openLink(item.uri);
				} else {
					const result = await rpc('resources/read', { uri: item.uri }, signal);
					result.contents.forEach(saveResource);
				}
			}
			return {};
		};
		bridge.onrequestdisplaymode = async () => ({ mode: 'inline' });
		bridge.onsizechange = ({ height }) => {
			if (height !== undefined && Number.isFinite(height))
				iframe.style.height = `${Math.max(100, Math.min(10000, height))}px`;
		};
		bridge.oninitialized = () => {
			initialized = true;
			clearTimeout(loadTimeout);
			status = '';
			void bridge!.sendToolInput({ arguments: app.arguments });
			void bridge!.sendToolResult(app.result);
		};
		bridge.onerror = () => {
			status = 'App communication failed';
		};
		observer = new ResizeObserver(() => {
			if (initialized)
				bridge?.sendHostContextChange({
					containerDimensions: { width: iframe.clientWidth, maxHeight: 10000 }
				});
		});
		observer.observe(iframe);
		await bridge.connect(new PostMessageTransport(iframe.contentWindow!, iframe.contentWindow!));
		if (closing) {
			await bridge.close();
			return;
		}
		// shortcut: apps needing browser storage require a separate origin; keep srcdoc opaque.
		iframe.srcdoc =
			injectCsp('', resource.csp) +
			injectCsp('', resource.additional_csp) +
			'<style>*{scrollbar-width:none}::-webkit-scrollbar{display:none}</style>' +
			resource.html;
	}

	function stop() {
		if (closing) return;
		closing = true;
		clearTimeout(loadTimeout);
		observer?.disconnect();
		confirmCall?.(false);
		lifetime.abort();
		if (initialized) {
			void bridge
				?.teardownResource({}, { timeout: 1000 })
				.catch(() => {})
				.finally(() => bridge?.close());
		} else {
			void bridge?.close();
		}
	}

	// Keep the frame mounted briefly so the app can acknowledge teardown before removal.
	function teardown(node: HTMLElement) {
		node.inert = true;
		stop();
		return { duration: initialized ? 1100 : 0 };
	}

	onMount(() => {
		loadTimeout = setTimeout(() => {
			status = 'App did not initialize';
			stop();
		}, 30000);
		void start().catch((error) => {
			if (!closing) {
				status = error.message;
				stop();
			}
		});
	});
	onDestroy(stop);
</script>

<div class="relative" out:teardown|global>
	{#if status}
		<p role="status" class="text-sm text-base-500">{$i18n.t(status)}</p>
	{:else if !initialized && !closing}
		<div
			class="absolute inset-0 grid place-items-center pointer-events-none"
			role="status"
			aria-label={$i18n.t('Loading')}
		>
			<Spinner />
		</div>
	{/if}
	<iframe
		bind:this={iframe}
		title={app.tool_name}
		class="block w-full border-0 rounded-xl"
		style="height:300px"
		sandbox="allow-scripts allow-downloads allow-popups"
		referrerpolicy="no-referrer"
	></iframe>
	{#if link}<a href={link} target="_blank" rel="noopener noreferrer" class="text-sm underline"
			>{$i18n.t('Open link')}</a
		>{/if}
</div>
{#if showConfirmation}
	<ConfirmDialog
		bind:show={showConfirmation}
		title={confirmationTitle}
		delayConfirm
		on:confirm={() => confirmCall?.(true)}
		on:cancel={() => confirmCall?.(false)}
	>
		<pre class="whitespace-pre-wrap break-words text-sm">{confirmationText}</pre>
	</ConfirmDialog>
{/if}
