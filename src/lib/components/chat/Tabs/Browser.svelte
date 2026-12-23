<script lang="ts">
	import { getContext, onMount } from 'svelte';
	import Dropdown from '../../common/Dropdown.svelte';
	import DropdownMenu from '../../common/DropdownMenu.svelte';
	import Switch from '../../common/Switch.svelte';
	import ChromeBrowser from './ChromeBrowser.svelte';
	import {
		getBrowserSession,
		updateBrowserSession,
		browserViewUrl,
		type BrowserSession
	} from '$lib/apis/machines/browser';
	import { MachineRequestError, type MachineTarget } from '$lib/apis/machines';
	import PortList from '../FileNav/PortList.svelte';
	import Icon from '../FileNav/Icon.svelte';
	import Tooltip from '../../common/Tooltip.svelte';

	const i18n = getContext<any>('i18n');
	// Dynamic keys for i18next-parser.
	// $i18n.t('Balanced')
	// $i18n.t('Crisp')
	export let target: MachineTarget | null = null;

	export let active = true;
	export let initialUrl = '';
	export let sessionId = '';
	export let onUnavailable: (message: string, status?: number) => void = () => {};
	let ready: Promise<void> = Promise.resolve();
	export async function bindChat(id: string) {
		await ready;
		if (sessionTarget?.context.chatId === id) return;
		if (sessionTarget?.context.chatId || !session || !sessionTarget)
			throw new Error('Browser is not connected');
		await updateBrowserSession(sessionTarget, session.id, { chat_id: id });
		sessionTarget.context.chatId = id;
	}
	export let overlay = false;
	export let onNavigate: (url: string, label: string) => void = () => {};
	export let onClose: (() => void) | null = null;
	let session: BrowserSession | null = null;
	let sessionTarget = target;
	let chrome: ChromeBrowser;
	let deviceMode: 'desktop' | 'mobile' = 'desktop';
	let optionsOpen = false;
	let quality: 'low' | 'balanced' | 'crisp' = 'balanced';
	let chromeBack = false;
	let chromeForward = false;
	$: viewUrl = session && sessionTarget ? browserViewUrl(sessionTarget, session) : '';
	$: if (session && sessionTarget) {
		void updateBrowserSession(sessionTarget, session.id, { active }).catch(() => {});
	}

	const persist = (url: string, title: string) => {
		if (session && sessionTarget)
			void updateBrowserSession(sessionTarget, session.id, { url, title }).catch(() => {});
	};
	const reload = () => chrome?.command('reload');
	let urlInput = initialUrl;
	let currentUrl = '';
	let addressInput: HTMLInputElement;
	let error = '';
	let connectionStatus = '';
	let loading = false;
	// A port is only reachable from the machine's own Chrome.
	$: externalUrl =
		/^https?:\/\//.test(currentUrl) && !isLocal(new URL(currentUrl)) ? currentUrl : '';

	const address = (value: string): URL => {
		const input = value.trim();
		const hasScheme = /^[a-z][a-z\d+.-]*:/i.test(input) && !/^[^/]+:\d+(?:[/?#]|$)/.test(input);
		const local = /^(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?=[:/?#]|$)/i.test(input);
		const url =
			/^[/?#]/.test(input) && currentUrl
				? new URL(input, currentUrl)
				: new URL(hasScheme ? input : `${local ? 'http' : 'https'}://${input}`);
		if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password)
			throw new Error($i18n.t('Enter an HTTP or HTTPS URL without credentials.'));
		return url;
	};
	const isLocal = (url: URL) =>
		['localhost', '127.0.0.1', '0.0.0.0', '[::1]'].includes(url.hostname);
	const navigate = (value = urlInput) => {
		if (!session || !value.trim()) return;
		try {
			const url = address(value);
			currentUrl = url.href;
			urlInput = url.href;
			chrome?.command('navigate', { url: url.href });
			persist(url.href, url.host);
			loading = true;
			error = '';
			onNavigate(url.href, url.host);
		} catch (reason) {
			error = reason instanceof Error ? reason.message : String(reason);
		}
	};
	onMount(() => {
		let disposed = false;
		const release = () => {
			if (session && sessionTarget)
				void updateBrowserSession(sessionTarget, session.id, {
					active: false
				}).catch(() => {});
		};
		const heartbeat = setInterval(() => {
			if (session && sessionTarget)
				void updateBrowserSession(sessionTarget, session.id, {}).catch(() => {});
		}, 60_000);
		window.addEventListener('pagehide', release);
		ready = (async () => {
			try {
				if (!sessionTarget || !sessionId) throw new Error('Session no longer available');
				let restored = await getBrowserSession(sessionTarget, sessionId);
				// Older Open Terminal releases open tabs in Proxy mode.
				if (restored.mode !== 'chrome')
					restored = await updateBrowserSession(sessionTarget, sessionId, { mode: 'chrome' });
				if (disposed) return;
				session = restored;
				currentUrl = restored.url;
				urlInput = restored.url;
				onNavigate(restored.url, restored.title || restored.url || 'Browser');
			} catch (reason) {
				if (disposed) return;
				error = String(reason);
				onUnavailable(error, reason instanceof MachineRequestError ? reason.status : undefined);
			}
		})();
		return () => {
			disposed = true;
			window.removeEventListener('pagehide', release);
			clearInterval(heartbeat);
			release();
		};
	});
</script>

<div class="flex h-full min-h-0 min-w-0 flex-col overflow-hidden">
	<div class="sr-only" aria-live="polite" aria-atomic="true">{error}</div>

	<div class="flex min-w-0 shrink-0 items-center gap-1 px-1.5 py-[3px] sm:px-2">
		{#each [{ name: 'Back', icon: 'chevron-left', disabled: !chromeBack, action: () => chrome?.command('back') }, { name: 'Forward', icon: 'chevron-right', disabled: !chromeForward, action: () => chrome?.command('forward') }, { name: 'Refresh', icon: 'refresh', disabled: !currentUrl, action: reload }] as button}
			<Tooltip content={$i18n.t(button.name)}
				><button
					type="button"
					class="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-base-500 transition-colors hover:bg-base-100 hover:text-base-700 disabled:pointer-events-none disabled:opacity-35 dark:hover:bg-base-0/6 dark:hover:text-base-300"
					disabled={button.disabled}
					aria-label={$i18n.t(button.name)}
					on:click={button.action}
					><Icon
						name={button.icon}
						class="size-3 {button.icon === 'refresh' && loading ? 'animate-spin' : ''}"
					/></button
				></Tooltip
			>
		{/each}
		<form class="relative min-w-0 flex-1" on:submit|preventDefault={() => navigate()}>
			<input
				bind:this={addressInput}
				bind:value={urlInput}
				on:click={() => addressInput.select()}
				aria-label={$i18n.t('URL')}
				placeholder="https://example.com"
				spellcheck="false"
				class="h-7 w-full min-w-0 rounded-full bg-transparent py-1 pe-8 ps-3 text-start text-xs font-normal text-base-700 outline-none transition-colors hover:bg-base-100/60 focus:bg-base-100 sm:px-8 sm:text-center dark:text-base-300 dark:hover:bg-base-0/5 dark:focus:bg-base-0/8"
			/>
			<Tooltip content={$i18n.t('Open in new tab')}
				><button
					type="button"
					disabled={!externalUrl}
					aria-label={$i18n.t('Open in new tab')}
					class="absolute top-1/2 end-1 z-10 grid h-5 w-5 -translate-y-1/2 place-items-center rounded-full text-xs text-base-500 hover:bg-base-200/60 disabled:pointer-events-none disabled:opacity-35 dark:hover:bg-base-0/8"
					on:click={() => window.open(externalUrl, '_blank', 'noopener,noreferrer')}>↗</button
				></Tooltip
			>
		</form>
		{#if session}
			<Dropdown align="end" bind:show={optionsOpen}>
				<button
					type="button"
					aria-label={$i18n.t('Browser options')}
					class="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-base-500 transition-colors hover:bg-base-100 hover:text-base-700 disabled:pointer-events-none disabled:opacity-35 dark:hover:bg-base-0/6 dark:hover:text-base-300"
					><Icon name="three-dots" class="size-3" /></button
				>
				<div slot="content">
					<DropdownMenu className="w-48 font-normal">
						{#each [{ value: 'low', label: 'Low' }, { value: 'balanced', label: 'Balanced' }, { value: 'crisp', label: 'Crisp' }] as item}
							<button
								type="button"
								role="menuitemradio"
								aria-checked={quality === item.value}
								on:click={() => {
									quality = item.value as typeof quality;
									optionsOpen = false;
								}}
								class="font-normal"
							>
								<span class="flex-1 text-start">{$i18n.t(item.label)}</span>
								{#if quality === item.value}<Icon name="check" class="size-3" />{/if}
							</button>
						{/each}
						<hr class="border-base-100 dark:border-base-800" />
						<button
							type="button"
							role="menuitemcheckbox"
							aria-checked={deviceMode === 'mobile'}
							class="font-normal"
							on:click={() => (deviceMode = deviceMode === 'mobile' ? 'desktop' : 'mobile')}
						>
							<span class="flex-1 whitespace-nowrap text-start">{$i18n.t('Mobile view')}</span>
							<div class="shrink-0" inert>
								<Switch state={deviceMode === 'mobile'} />
							</div>
						</button>
					</DropdownMenu>
				</div>
			</Dropdown>
		{/if}

		{#if onClose}<button
				type="button"
				aria-label={$i18n.t('Close')}
				class="flex size-5 shrink-0 items-center justify-center text-base-500 dark:text-base-400"
				on:click={onClose}><Icon name="xmark" class="size-2.75" /></button
			>{/if}
	</div>
	{#if error}
		<p class="px-2 py-1 text-xs text-base-500 dark:text-base-400">{error}</p>
	{:else if connectionStatus}
		<p role="status" class="px-2 py-1 text-xs text-base-500 dark:text-base-400">
			{$i18n.t(connectionStatus)}
		</p>
	{/if}
	<div class="relative min-h-0 flex-1">
		{#if overlay}<div class="absolute inset-0 z-10"></div>{/if}
		{#if session}
			<div class="h-full" class:hidden={!currentUrl}>
				<ChromeBrowser
					bind:this={chrome}
					streamUrl={`${viewUrl}/stream`}
					{active}
					mobile={deviceMode === 'mobile'}
					{quality}
					onError={(message) => (error = message)}
					onStatus={(message) => (connectionStatus = message)}
					onState={(state) => {
						if (!state.url) return;
						if (currentUrl !== state.url || document.activeElement !== addressInput)
							urlInput = state.url;
						currentUrl = state.url;
						chromeBack = state.canGoBack;
						chromeForward = state.canGoForward;
						loading = false;
						onNavigate(state.url, state.title.trim() || new URL(state.url).host);
					}}
				/>
			</div>
		{/if}
		{#if !currentUrl}<div class="flex h-full overflow-y-auto p-6">
				<div class="m-auto w-full max-w-xs">
					<div class="flex items-center gap-2 text-sm text-base-700 dark:text-base-200">
						<Icon name="browser" strokeWidth={1.4} class="size-4.5 text-base-400" />
						{$i18n.t('Browser')}
					</div>
					{#if target}
						<div class="mt-3">
							<PortList
								{target}
								{active}
								on:previewPort={(event) => navigate(`http://localhost:${event.detail}/`)}
							/>
						</div>
					{/if}
				</div>
			</div>{/if}
	</div>
</div>
