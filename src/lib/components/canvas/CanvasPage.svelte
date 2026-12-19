<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext } from 'svelte';

	import { config, settings } from '$lib/stores';
	import { getFileContentById } from '$lib/apis/files';
	import {
		getVisualizationVendor,
		repairVisualizationHtml,
		visualizationContext,
		visualizationDocument
	} from '$lib/utils/visualizations/frame';

	/** The file that holds the page of an HTML node. */
	export let file: string;
	export let title: string;
	/** The page was drawn: how tall it is, or null when it can't say. */
	export let onDrawn: (height: number | null) => void;

	const i18n: typeof i18nType = getContext('i18n');

	let port: MessagePort | null = null;
	let drawn = false;
	let error = '';
	let answer: ((picture: Blob | null) => void) | null = null;

	// As wide as the node, with room around a page that brings none of its own.
	$: srcdoc = visualizationDocument(
		$config?.ui?.iframe_csp ?? '',
		'#visualization-root{padding:.75rem}'
	);

	/** The page as it looks now, or null when it can't be drawn. */
	export const draw = () =>
		new Promise<Blob | null>((resolve) => {
			answer?.(null);
			const timeout = setTimeout(() => answer?.(null), 5000);
			answer = (picture) => {
				clearTimeout(timeout);
				answer = null;
				resolve(picture);
			};
			if (error) answer(null);
			else if (drawn) port?.postMessage({ type: 'picture' });
		});

	// The page runs in a sandbox with no origin and no network; all it gets comes over this port.
	const connect = (frame: HTMLIFrameElement) => {
		let closed = false;
		let loads = 0;
		let height: number | null = null;
		let settling: ReturnType<typeof setTimeout> | undefined;
		port = null;
		drawn = false;
		error = '';

		const fail = (reason: unknown) => {
			if (closed) return;
			error = reason instanceof Error ? reason.message : `${reason}`;
			if (!drawn) onDrawn(null);
			answer?.(null);
		};
		// Scripts may fill the page just after it is drawn, so its height counts once it stays the same.
		const settle = (next: unknown) => {
			if (typeof next === 'number' && Number.isFinite(next)) height = next;
			clearTimeout(settling);
			settling = setTimeout(() => onDrawn(height), 300);
		};
		const timeout = setTimeout(() => {
			if (!drawn) fail($i18n.t('Visualization could not start.'));
		}, 10000);

		const open = async (channel: MessagePort) => {
			const html = new TextDecoder().decode((await getFileContentById(file)) ?? undefined);
			const executeScripts = $settings?.iframeSandboxAllowScripts ?? true;
			const chartSource =
				executeScripts && /\bChart\b/.test(html)
					? await getVisualizationVendor('chartjs')
					: undefined;
			channel.postMessage({
				type: 'finalize',
				html: repairVisualizationHtml(html),
				chartSource,
				executeScripts
			});
		};

		const onMessage = async (event: MessageEvent) => {
			if (
				port ||
				event.source !== frame.contentWindow ||
				event.data?.type !== 'visualization:connect-ready'
			)
				return;
			const channel = new MessageChannel();
			port = channel.port1;
			channel.port1.onmessage = ({ data }) => {
				if (closed) return;
				if (data?.type === 'ready') open(channel.port1).catch(fail);
				else if (data?.type === 'initialized') {
					clearTimeout(timeout);
					drawn = true;
					settle(data.height);
					if (answer) channel.port1.postMessage({ type: 'picture' });
				} else if (data?.type === 'height' && drawn) settle(data.value);
				else if (data?.type === 'picture') answer?.(data.image instanceof Blob ? data.image : null);
				else if (data?.type === 'error') fail(String(data.message).slice(0, 500));
				// There is no chat here to send a message to.
				else if (data?.type === 'send-message')
					channel.port1.postMessage({
						type: 'send-message-result',
						requestId: data.requestId,
						sent: false
					});
			};
			frame.contentWindow?.postMessage({ type: 'visualization:connect' }, '*', [channel.port2]);
			try {
				const purifierSource = await getVisualizationVendor('purifier');
				channel.port1.postMessage({
					type: 'init',
					purifierSource,
					context: visualizationContext($i18n.language)
				});
			} catch (reason) {
				fail(reason);
			}
		};
		const onLoad = () => {
			if (++loads < 2) return;
			port?.close();
			fail($i18n.t('Visualization stopped after navigation.'));
		};
		const observer = new MutationObserver(() =>
			port?.postMessage({ type: 'context', context: visualizationContext($i18n.language) })
		);

		window.addEventListener('message', onMessage);
		frame.addEventListener('load', onLoad);
		observer.observe(document.documentElement, {
			attributes: true,
			attributeFilter: ['class', 'dir', 'lang', 'style']
		});
		return {
			destroy() {
				closed = true;
				clearTimeout(timeout);
				clearTimeout(settling);
				answer?.(null);
				port?.close();
				observer.disconnect();
				window.removeEventListener('message', onMessage);
				frame.removeEventListener('load', onLoad);
			}
		};
	};
</script>

{#key file}
	<iframe
		use:connect
		{srcdoc}
		{title}
		sandbox="allow-scripts"
		referrerpolicy="no-referrer"
		class="block size-full border-0"
	></iframe>
{/key}
{#if error}
	<p
		role="status"
		class="absolute inset-x-0 bottom-0 bg-base-0 px-3 py-1 text-xs text-red-600 dark:bg-base-950 dark:text-red-400"
	>
		{error}
	</p>
{/if}
