<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	// @ts-expect-error The existing SortableJS dependency does not ship declarations.
	import Sortable from 'sortablejs';
	import { createEventDispatcher, onDestroy, onMount, getContext, tick } from 'svelte';

	const dispatch = createEventDispatcher();

	import { getOllamaConfig, updateOllamaConfig } from '$lib/apis/ollama';
	import { getOpenAIConfig, updateOpenAIConfig, getOpenAIModels } from '$lib/apis/openai';
	import { getModels as _getModels, getBackendConfig } from '$lib/apis';

	import { config, models, settings, socket, user } from '$lib/stores';

	import Switch from '$lib/components/common/Switch.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import GlobeAlt from '$lib/components/icons/GlobeAlt.svelte';
	import ChatBubble from '$lib/components/icons/ChatBubble.svelte';
	import ChatLines from '$lib/components/icons/ChatLines.svelte';
	import Server from '$lib/components/icons/Server.svelte';

	import OpenAIConnection from './Connections/OpenAIConnection.svelte';
	import AddConnectionModal from '$lib/components/AddConnectionModal.svelte';
	import OllamaConnection from './Connections/OllamaConnection.svelte';
	import AdminSettingRow from './AdminSettingRow.svelte';
	import AdminSettingSection from './AdminSettingSection.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import FilterMenu from '$lib/components/workspace/common/FilterMenu.svelte';
	import CatalogModal from '$lib/components/common/CatalogModal.svelte';
	import { getConnectionsCatalog } from '$lib/apis/configs';
	import {
		getRuntimes,
		removeRuntime,
		restartRuntime,
		setRuntimeEnabled,
		streamRuntimeLogs,
		updateRuntime,
		type Runtime
	} from '$lib/apis/runtimes';
	import AddRuntimeModal from '$lib/components/AddRuntimeModal.svelte';
	import RuntimeModelsModal from '$lib/components/RuntimeModelsModal.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Cube from '$lib/components/icons/Cube.svelte';
	import ArrowPath from '$lib/components/icons/ArrowPath.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import ArrowUpCircle from '$lib/components/icons/ArrowUpCircle.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import ExperimentalBadge from '$lib/components/common/ExperimentalBadge.svelte';
	import CommandLine from '$lib/components/icons/CommandLine.svelte';
	import EllipsisVertical from '$lib/components/icons/EllipsisVertical.svelte';
	import Cog6 from '$lib/components/icons/Cog6.svelte';
	import ManageOllamaModal from './Connections/ManageOllamaModal.svelte';
	import { catalogLogoImage } from '$lib/utils';
	import { withListFocus } from '$lib/utils/listFocus';

	const i18n: any = getContext('i18n');

	const getModels = async () => {
		const models = await _getModels(getAccessToken(), false, true);
		return models;
	};

	// External
	let OLLAMA_BASE_URLS: string[] = [''];
	let OLLAMA_API_CONFIGS: any = {};

	let OPENAI_API_KEYS: string[] = [''];
	let OPENAI_API_BASE_URLS: string[] = [''];
	let OPENAI_API_CONFIGS: any = {};

	let ENABLE_OPENAI_API: null | boolean = null;
	let ENABLE_OLLAMA_API: null | boolean = null;

	let pipelineUrls: Record<string, boolean> = {};
	let showAddOpenAIConnectionModal = false;
	let showAddOllamaConnectionModal = false;
	let connectionListElement: HTMLDivElement;
	let addConnectionButton: HTMLButtonElement;
	// The add menu offers Open Responses-Compatible as its own choice, preselecting the Responses API.
	let addResponsesConnection = false;
	let showProviderCatalogModal = false;
	// A provider picked in Search providers, opened in Add Connection with its URL and API type filled in.
	let catalogConnection: any = null;

	let runtimes: Runtime[] = [];
	let showAddRuntimeModal = false;
	let selectedRuntime: Runtime | null = null;
	let showRemoveRuntime = false;
	let showForceRemoveRuntime = false;
	let showRuntimeModels = false;
	let runtimeBusy = '';

	// The two global switches sit under a collapsed Advanced row; each connection has its own switch.
	let showAdvanced = false;

	// Search, filter and sort over both connection types; each row keeps its index in its own list.
	let searchValue = '';
	let searchInput: HTMLInputElement;
	let typeFilter = '';
	let statusFilter = '';
	let sortOrder = '';
	$: connectionEntries = [
		...OPENAI_API_BASE_URLS.map((url, idx) => ({
			type: 'openai',
			idx,
			url,
			name: OPENAI_API_CONFIGS?.[idx]?.name ?? '',
			order: OPENAI_API_CONFIGS?.[idx]?.order ?? Infinity,
			enabled: ENABLE_OPENAI_API && (OPENAI_API_CONFIGS?.[idx]?.enable ?? true)
		})),
		...OLLAMA_BASE_URLS.map((url, idx) => ({
			type: 'ollama',
			idx,
			url,
			name: OLLAMA_API_CONFIGS?.[idx]?.name ?? '',
			order: OLLAMA_API_CONFIGS?.[idx]?.order ?? Infinity,
			enabled: ENABLE_OLLAMA_API && (OLLAMA_API_CONFIGS?.[idx]?.enable ?? true)
		}))
	].sort((a, b) => (a.order === b.order ? 0 : a.order - b.order));
	$: runtimeUrls = new Set(runtimes.map((runtime) => runtime.url));
	$: visibleConnections = connectionEntries
		.filter((entry) => !runtimeUrls.has(entry.url))
		.filter((entry) => !typeFilter || entry.type === typeFilter)
		.filter((entry) => !statusFilter || (statusFilter === 'enabled') === entry.enabled)
		.filter((entry) =>
			`${entry.name} ${entry.url}`.toLowerCase().includes(searchValue.trim().toLowerCase())
		)
		.sort((a, b) =>
			sortOrder === 'url'
				? a.url.localeCompare(b.url)
				: sortOrder === 'type'
					? a.type.localeCompare(b.type)
					: 0
		);

	const saveConnectionOrder = async () => {
		try {
			await Promise.all([
				updateOpenAIConfig(getAccessToken(), {
					ENABLE_OPENAI_API: ENABLE_OPENAI_API ?? false,
					OPENAI_API_BASE_URLS,
					OPENAI_API_KEYS,
					OPENAI_API_CONFIGS
				}),
				updateOllamaConfig(getAccessToken(), {
					ENABLE_OLLAMA_API: ENABLE_OLLAMA_API ?? false,
					OLLAMA_BASE_URLS,
					OLLAMA_API_CONFIGS
				})
			]);
			models.set(await getModels());
		} catch (error) {
			toast.error(`${error}`);
			await loadConnections();
		}
	};

	// Model routing uses the list indexes, so the order is kept in each connection's config.
	const moveConnection = (from: number, to: number) => {
		if (from === to || to < 0 || to >= visibleConnections.length) return;

		const moved = [...visibleConnections];
		moved.splice(to, 0, ...moved.splice(from, 1));

		const visible = new Set(visibleConnections);
		const ordered = connectionEntries.map((entry) =>
			visible.has(entry) ? (moved.shift() ?? entry) : entry
		);

		const openaiConfigs = { ...OPENAI_API_CONFIGS };
		const ollamaConfigs = { ...OLLAMA_API_CONFIGS };
		ordered.forEach(({ type, idx, url }, order) => {
			const configs = type === 'openai' ? openaiConfigs : ollamaConfigs;
			configs[idx] = { ...(configs[idx] ?? configs[url] ?? {}), order };
		});
		OPENAI_API_CONFIGS = openaiConfigs;
		OLLAMA_API_CONFIGS = ollamaConfigs;

		saveConnectionOrder();
	};

	const sortable = (node: HTMLElement) => {
		const instance = new Sortable(node, {
			animation: 150,
			handle: '.connection-item-handle',
			onUpdate: ({ item, oldIndex, newIndex }: any) => {
				// Put the row back; Svelte moves it once the order changes.
				item.remove();
				node.insertBefore(item, node.children[oldIndex] ?? null);
				moveConnection(oldIndex, newIndex);
			}
		});
		return { destroy: () => instance.destroy() };
	};

	const updateOpenAIHandler = async () => {
		if (ENABLE_OPENAI_API !== null) {
			// Remove trailing slashes
			OPENAI_API_BASE_URLS = OPENAI_API_BASE_URLS.map((url) => url.replace(/\/$/, ''));

			// Check if API KEYS length is same than API URLS length
			if (OPENAI_API_KEYS.length !== OPENAI_API_BASE_URLS.length) {
				// if there are more keys than urls, remove the extra keys
				if (OPENAI_API_KEYS.length > OPENAI_API_BASE_URLS.length) {
					OPENAI_API_KEYS = OPENAI_API_KEYS.slice(0, OPENAI_API_BASE_URLS.length);
				}

				// if there are more urls than keys, add empty keys
				if (OPENAI_API_KEYS.length < OPENAI_API_BASE_URLS.length) {
					const diff = OPENAI_API_BASE_URLS.length - OPENAI_API_KEYS.length;
					for (let i = 0; i < diff; i++) {
						OPENAI_API_KEYS.push('');
					}
				}
			}

			const res = await updateOpenAIConfig(getAccessToken(), {
				ENABLE_OPENAI_API: ENABLE_OPENAI_API,
				OPENAI_API_BASE_URLS: OPENAI_API_BASE_URLS,
				OPENAI_API_KEYS: OPENAI_API_KEYS,
				OPENAI_API_CONFIGS: OPENAI_API_CONFIGS
			}).catch((error) => {
				toast.error(`${error}`);
			});

			if (res) {
				toast.success($i18n.t('OpenAI API settings updated'));
				await models.set(await getModels());
			}
		}
	};

	const updateOllamaHandler = async () => {
		if (ENABLE_OLLAMA_API !== null) {
			// Remove trailing slashes
			OLLAMA_BASE_URLS = OLLAMA_BASE_URLS.map((url) => url.replace(/\/$/, ''));

			const res = await updateOllamaConfig(getAccessToken(), {
				ENABLE_OLLAMA_API: ENABLE_OLLAMA_API,
				OLLAMA_BASE_URLS: OLLAMA_BASE_URLS,
				OLLAMA_API_CONFIGS: OLLAMA_API_CONFIGS
			}).catch((error) => {
				toast.error(`${error}`);
			});

			if (res) {
				toast.success($i18n.t('Ollama API settings updated'));
				await models.set(await getModels());
			}
		}
	};

	const addOpenAIConnectionHandler = async (connection: any) => {
		OPENAI_API_BASE_URLS = [...OPENAI_API_BASE_URLS, connection.url];
		OPENAI_API_KEYS = [...OPENAI_API_KEYS, connection.key];
		OPENAI_API_CONFIGS[OPENAI_API_BASE_URLS.length - 1] = connection.config;

		await updateOpenAIHandler();
	};

	const addOllamaConnectionHandler = async (connection: any) => {
		OLLAMA_BASE_URLS = [...OLLAMA_BASE_URLS, connection.url];
		OLLAMA_API_CONFIGS[OLLAMA_BASE_URLS.length - 1] = {
			...connection.config,
			key: connection.key
		};

		await updateOllamaHandler();
	};

	const loadRuntimes = async () => {
		runtimes = await getRuntimes(getAccessToken()).catch(() => []);
	};

	const runtimeChanged = async () => {
		await Promise.all([loadRuntimes(), loadConnections()]);
		await models.set(await getModels());
	};

	const runtimeAction = async (runtime: Runtime, action: () => Promise<unknown>) => {
		runtimeBusy = runtime.id;
		try {
			await action();
		} catch (e) {
			toast.error(e instanceof Error ? e.message : String(e));
			return false;
		} finally {
			runtimeBusy = '';
		}
		return true;
	};

	let showRuntimeConnection = false;
	let runtimeConnection: { type: 'openai' | 'ollama'; idx: number } | null = null;
	const connectionOf = (runtime: Runtime) => {
		const idx = (runtime.connection === 'ollama' ? OLLAMA_BASE_URLS : OPENAI_API_BASE_URLS).indexOf(
			runtime.url
		);
		return idx === -1 ? null : { type: runtime.connection, idx };
	};

	let showManageOllama = false;
	let manageOllamaIdx = 0;
	const openRuntimeModels = (runtime: Runtime) => {
		selectedRuntime = runtime;
		if (runtime.type !== 'ollama') {
			showRuntimeModels = true;
			return;
		}
		const idx = OLLAMA_BASE_URLS.indexOf(runtime.url);
		if (idx !== -1) {
			manageOllamaIdx = idx;
			showManageOllama = true;
		}
	};

	let showRuntimeLogs = false;
	let runtimeLogs = '';
	let runtimeLogsElement: HTMLPreElement;
	let runtimeLogsAbort: AbortController | null = null;
	const followRuntimeLogs = async (runtime: Runtime) => {
		runtimeLogsAbort?.abort();
		const controller = new AbortController();
		runtimeLogsAbort = controller;
		runtimeLogs = '';
		try {
			await streamRuntimeLogs(
				getAccessToken(),
				runtime.id,
				async (text) => {
					const atEnd =
						!runtimeLogsElement ||
						runtimeLogsElement.scrollHeight - runtimeLogsElement.scrollTop <=
							runtimeLogsElement.clientHeight + 1;
					runtimeLogs += text;
					await tick();
					if (atEnd && runtimeLogsElement)
						runtimeLogsElement.scrollTop = runtimeLogsElement.scrollHeight;
				},
				controller.signal
			);
		} catch (e) {
			if ((e as Error)?.name !== 'AbortError')
				toast.error(e instanceof Error ? e.message : String(e));
		}
	};
	$: if (!showRuntimeLogs && runtimeLogsAbort) {
		runtimeLogsAbort.abort();
		runtimeLogsAbort = null;
	}
	onDestroy(() => runtimeLogsAbort?.abort());

	const toggleRuntime = async (runtime: Runtime, enabled: boolean) => {
		await runtimeAction(runtime, () => setRuntimeEnabled(getAccessToken(), runtime.id, enabled));
		await runtimeChanged();
	};

	const updateRuntimeHandler = async (runtime: Runtime) => {
		runtimeBusy = runtime.id;
		try {
			const result = await updateRuntime(getAccessToken(), runtime.id);
			if (result.updating) await loadRuntimes();
			else toast.success($i18n.t('{{name}} is up to date', { name: runtime.name }));
		} catch (e) {
			toast.error(e instanceof Error ? e.message : String(e));
		} finally {
			runtimeBusy = '';
		}
	};

	const removeRuntimeHandler = async (runtime: Runtime, force = false) => {
		const removed = await runtimeAction(runtime, () =>
			removeRuntime(getAccessToken(), runtime.id, force)
		);
		if (!removed) {
			showForceRemoveRuntime = !force;
			return;
		}
		await runtimeChanged();
	};

	const loadConnections = async () => {
		if ($user?.role === 'admin') {
			let ollamaConfig: any = {};
			let openaiConfig: any = {};

			await Promise.all([
				(async () => {
					ollamaConfig = await getOllamaConfig(getAccessToken());
				})(),
				(async () => {
					openaiConfig = await getOpenAIConfig(getAccessToken());
				})()
			]);

			ENABLE_OPENAI_API = openaiConfig.ENABLE_OPENAI_API;
			ENABLE_OLLAMA_API = ollamaConfig.ENABLE_OLLAMA_API;

			OPENAI_API_BASE_URLS = openaiConfig.OPENAI_API_BASE_URLS;
			OPENAI_API_KEYS = openaiConfig.OPENAI_API_KEYS;
			OPENAI_API_CONFIGS = openaiConfig.OPENAI_API_CONFIGS;

			OLLAMA_BASE_URLS = ollamaConfig.OLLAMA_BASE_URLS;
			OLLAMA_API_CONFIGS = ollamaConfig.OLLAMA_API_CONFIGS;

			if (ENABLE_OPENAI_API) {
				// get url and idx
				for (const [idx, url] of OPENAI_API_BASE_URLS.entries()) {
					if (!OPENAI_API_CONFIGS[idx]) {
						// Legacy support, url as key
						OPENAI_API_CONFIGS[idx] = OPENAI_API_CONFIGS[url] || {};
					}
				}

				OPENAI_API_BASE_URLS.forEach(async (url, idx) => {
					OPENAI_API_CONFIGS[idx] = OPENAI_API_CONFIGS[idx] || {};
					if (!(OPENAI_API_CONFIGS[idx]?.enable ?? true)) {
						return;
					}
					const res = await getOpenAIModels(getAccessToken(), idx);
					if (res.pipelines) {
						pipelineUrls[url] = true;
					}
				});
			}

			if (ENABLE_OLLAMA_API) {
				for (const [idx, url] of OLLAMA_BASE_URLS.entries()) {
					if (!OLLAMA_API_CONFIGS[idx]) {
						OLLAMA_API_CONFIGS[idx] = OLLAMA_API_CONFIGS[url] || {};
					}
				}
			}
		}
	};

	const onRuntimeProgress = async (event: any) => {
		const data = event?.data;
		if (data?.type === 'runtimes:pull' && data.step === 'done') models.set(await getModels());
		if (data?.type !== 'runtimes:progress') return;
		if (data.step === 'connect') loadRuntimes();
		else if (data.step === 'ready' || data.step === 'error') runtimeChanged();
	};

	onMount(async () => {
		if ($config?.features?.enable_runtimes) {
			loadRuntimes();
			$socket?.on('events', onRuntimeProgress);
		}
		await loadConnections();
	});
	onDestroy(() => $socket?.off('events', onRuntimeProgress));

	const submitHandler = async () => {
		updateOpenAIHandler();
		updateOllamaHandler();

		dispatch('save');

		await config.set(await getBackendConfig());
	};
</script>

<AddConnectionModal
	responses={addResponsesConnection}
	connection={catalogConnection}
	bind:show={showAddOpenAIConnectionModal}
	onSubmit={addOpenAIConnectionHandler}
/>

<CatalogModal
	bind:show={showProviderCatalogModal}
	title={$i18n.t('settings.admin.connections.searchProviders.label')}
	emptyText={$i18n.t('No providers found')}
	load={async () => (await getConnectionsCatalog(getAccessToken())).providers}
	subtitle={(provider) => new URL(provider.base_url).host}
	tooltip={(provider) => provider.base_url}
	badge={(provider) => (provider.protocol === 'responses' ? $i18n.t('Responses') : '')}
	onSelect={async (provider: any) => {
		catalogConnection = {
			url: provider.base_url,
			key: '',
			config: {
				...(provider.protocol === 'responses' ? { api_type: 'responses' } : {}),
				...(provider.logo_url
					? { profile_image_url: await catalogLogoImage(provider.logo_url) }
					: {})
			}
		};
		showAddOpenAIConnectionModal = true;
	}}
/>

<AddRuntimeModal bind:show={showAddRuntimeModal} />
<ManageOllamaModal bind:show={showManageOllama} urlIdx={manageOllamaIdx} />
<RuntimeModelsModal
	bind:show={showRuntimeModels}
	runtime={selectedRuntime}
	onChange={runtimeChanged}
/>
{#if runtimeConnection}
	<AddConnectionModal
		edit
		managed
		ollama={runtimeConnection.type === 'ollama'}
		bind:show={showRuntimeConnection}
		connection={runtimeConnection.type === 'ollama'
			? {
					url: OLLAMA_BASE_URLS[runtimeConnection.idx],
					key: OLLAMA_API_CONFIGS[runtimeConnection.idx]?.key ?? '',
					config: OLLAMA_API_CONFIGS[runtimeConnection.idx]
				}
			: {
					url: OPENAI_API_BASE_URLS[runtimeConnection.idx],
					key: OPENAI_API_KEYS[runtimeConnection.idx],
					config: OPENAI_API_CONFIGS[runtimeConnection.idx]
				}}
		onSubmit={(connection: any) => {
			if (!runtimeConnection) return;
			const idx = runtimeConnection.idx;
			if (runtimeConnection.type === 'ollama') {
				OLLAMA_API_CONFIGS[idx] = { ...connection.config, key: connection.key };
				updateOllamaHandler();
			} else {
				OPENAI_API_KEYS[idx] = connection.key;
				OPENAI_API_CONFIGS[idx] = connection.config;
				updateOpenAIHandler();
			}
		}}
	/>
{/if}
<Modal size="md" bind:show={showRuntimeLogs} ariaLabel={$i18n.t('Logs')}>
	<div class="flex items-center justify-between px-4 pb-2 pt-3 dark:text-base-100">
		<h2 class="min-w-0 truncate text-sm font-medium">
			{$i18n.t('Logs')}
			<span class="font-normal text-base-400 dark:text-base-500">{selectedRuntime?.name ?? ''}</span
			>
		</h2>
		<button
			type="button"
			class="shrink-0"
			on:click={() => (showRuntimeLogs = false)}
			aria-label={$i18n.t('Close')}><XMark className="size-4" /></button
		>
	</div>
	<div class="px-4 pb-4">
		<pre
			bind:this={runtimeLogsElement}
			tabindex="0"
			role="region"
			aria-label={$i18n.t('Logs')}
			class="h-[24rem] max-h-[60vh] overflow-auto whitespace-pre rounded-lg bg-base-50 p-2 font-mono text-[0.6875rem] leading-relaxed text-base-600 dark:bg-base-850 dark:text-base-400">{runtimeLogs ||
				$i18n.t('No logs yet.')}</pre>
	</div>
</Modal>
<ConfirmDialog
	bind:show={showRemoveRuntime}
	message={$i18n.t(
		'Remove this runtime? It is stopped and deleted from the computer, with its connection.'
	)}
	confirmLabel={$i18n.t('Remove')}
	on:confirm={() => selectedRuntime && removeRuntimeHandler(selectedRuntime)}
/>
<ConfirmDialog
	bind:show={showForceRemoveRuntime}
	message={$i18n.t(
		"Couldn't reach the computer to delete the runtime. Remove it from Open WebUI anyway?"
	)}
	confirmLabel={$i18n.t('Remove')}
	on:confirm={() => selectedRuntime && removeRuntimeHandler(selectedRuntime, true)}
/>

<AddConnectionModal
	ollama
	bind:show={showAddOllamaConnectionModal}
	onSubmit={addOllamaConnectionHandler}
/>

<form class="flex h-full flex-col justify-between text-sm" on:submit|preventDefault={submitHandler}>
	<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
		{#if ENABLE_OPENAI_API !== null && ENABLE_OLLAMA_API !== null}
			<!-- $i18n.t('settings.admin.connections.sections.userConnections.title') -->
			<AdminSettingSection title={$i18n.t('settings.admin.connections.title')} first>
				<div class="flex shrink-0 items-center w-full gap-2">
					<div class="flex min-w-0 flex-1 items-center gap-1.5">
						<Search className="size-3.5 shrink-0 text-base-400 dark:text-base-600" />
						<div class="sr-only" aria-live="polite" aria-atomic="true">
							{#if searchValue || typeFilter || statusFilter}
								{visibleConnections.length === 0
									? $i18n.t('No results found')
									: visibleConnections.length === 1
										? $i18n.t('1 item')
										: $i18n.t('{{count}} items', { count: visibleConnections.length })}
							{/if}
						</div>
						<input
							bind:this={searchInput}
							class="min-w-0 flex-1 bg-transparent py-0.5 text-xs text-base-700 outline-hidden placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700"
							bind:value={searchValue}
							placeholder={$i18n.t('Search')}
							aria-label={$i18n.t('Search')}
						/>
						{#if searchValue}
							<button
								class="rounded-full py-0.5 text-base-500 transition hover:text-base-900 dark:text-base-400 dark:hover:text-base-100"
								type="button"
								aria-label={$i18n.t('Clear search')}
								on:click={() => {
									searchValue = '';
									searchInput?.focus();
								}}
							>
								<XMark className="size-3" strokeWidth="2" />
							</button>
						{/if}
					</div>
					<div class="flex shrink-0 items-center gap-1">
						<FilterMenu
							sections={[
								{
									label: $i18n.t('Type'),
									value: typeFilter,
									items: [
										{
											value: 'openai',
											label: $i18n.t('settings.admin.connections.openaiApi.label')
										},
										{
											value: 'ollama',
											label: $i18n.t('settings.admin.connections.ollamaApi.label')
										}
									],
									onChange: (value) => (typeFilter = value)
								},
								{
									label: $i18n.t('Status'),
									value: statusFilter,
									items: [
										{ value: 'enabled', label: $i18n.t('Enabled') },
										{ value: 'disabled', label: $i18n.t('Disabled') }
									],
									onChange: (value) => (statusFilter = value)
								},
								{
									label: $i18n.t('Sort'),
									value: sortOrder,
									items: [
										{ value: 'url', label: $i18n.t('URL') },
										{ value: 'type', label: $i18n.t('Type') }
									],
									onChange: (value) => (sortOrder = value)
								}
							]}
						/>
						<Dropdown closeOnSelect align="end">
							<button
								bind:this={addConnectionButton}
								class="relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0"
								type="button"
								aria-label={$i18n.t('settings.admin.connections.addConnection.label')}
								title={$i18n.t('settings.admin.connections.addConnection.label')}
							>
								<Plus className="size-3.5" />
							</button>

							<div slot="content">
								<DropdownMenu className="min-w-[10.625rem] shadow-sm">
									{#if !$config?.features?.offline_mode}
										<button
											class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
											type="button"
											on:click={() => (showProviderCatalogModal = true)}
										>
											<GlobeAlt className="size-3.5 shrink-0" />
											{$i18n.t('settings.admin.connections.searchProviders.label')}
										</button>
									{/if}
									{#if !$config?.features?.offline_mode}
										<hr class="mx-1 my-0.5 border-base-50/30 dark:border-base-800/30" />
									{/if}
									<button
										class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
										type="button"
										on:click={() => {
											catalogConnection = null;
											addResponsesConnection = false;
											showAddOpenAIConnectionModal = true;
										}}
									>
										<ChatBubble className="size-3.5 shrink-0" />
										{$i18n.t('settings.admin.connections.openaiApi.label')} ({$i18n.t(
											'Chat Completions'
										)})
									</button>
									<button
										class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
										type="button"
										on:click={() => {
											catalogConnection = null;
											addResponsesConnection = true;
											showAddOpenAIConnectionModal = true;
										}}
									>
										<ChatLines className="size-3.5 shrink-0" />
										{$i18n.t('settings.admin.connections.openaiApi.label')} ({$i18n.t('Responses')})
									</button>
									<button
										class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
										type="button"
										on:click={() => (showAddOllamaConnectionModal = true)}
									>
										<Server className="size-3.5 shrink-0" />
										{$i18n.t('settings.admin.connections.ollamaApi.label')}
									</button>
								</DropdownMenu>
							</div>
						</Dropdown>
					</div>
				</div>

				<div bind:this={connectionListElement} class="flex flex-col gap-2" use:sortable>
					{#each visibleConnections as entry (`${entry.type}-${entry.idx}`)}
						<div
							class="flex items-center"
							class:opacity-50={entry.type === 'openai' ? !ENABLE_OPENAI_API : !ENABLE_OLLAMA_API}
						>
							{#if !sortOrder && visibleConnections.length > 1}
								<div class="shrink-0 pe-1 text-base-400 dark:text-base-600">
									<Tooltip content={$i18n.t('Drag to reorder')}>
										<EllipsisVertical className="size-3.5 cursor-move connection-item-handle" />
									</Tooltip>
								</div>
							{/if}
							<div class="min-w-0 flex-1">
								{#if entry.type === 'openai'}
									<OpenAIConnection
										bind:url={OPENAI_API_BASE_URLS[entry.idx]}
										bind:key={OPENAI_API_KEYS[entry.idx]}
										bind:config={OPENAI_API_CONFIGS[entry.idx]}
										pipeline={pipelineUrls[entry.url] ? true : false}
										onSubmit={() => {
											updateOpenAIHandler();
										}}
										onDelete={() =>
											withListFocus(
												connectionListElement,
												entry.url,
												() => {
													OPENAI_API_BASE_URLS = OPENAI_API_BASE_URLS.filter(
														(url, urlIdx) => entry.idx !== urlIdx
													);
													OPENAI_API_KEYS = OPENAI_API_KEYS.filter(
														(key, keyIdx) => entry.idx !== keyIdx
													);

													let newConfig: any = {};
													OPENAI_API_BASE_URLS.forEach((url, newIdx) => {
														newConfig[newIdx] =
															OPENAI_API_CONFIGS[newIdx < entry.idx ? newIdx : newIdx + 1];
													});
													OPENAI_API_CONFIGS = newConfig;
													updateOpenAIHandler();
												},
												addConnectionButton
											)}
									/>
								{:else}
									<OllamaConnection
										bind:url={OLLAMA_BASE_URLS[entry.idx]}
										bind:config={OLLAMA_API_CONFIGS[entry.idx]}
										idx={entry.idx}
										onSubmit={() => {
											updateOllamaHandler();
										}}
										onDelete={() =>
											withListFocus(
												connectionListElement,
												entry.url,
												() => {
													OLLAMA_BASE_URLS = OLLAMA_BASE_URLS.filter(
														(url, urlIdx) => entry.idx !== urlIdx
													);

													let newConfig: any = {};
													OLLAMA_BASE_URLS.forEach((url, newIdx) => {
														newConfig[newIdx] =
															OLLAMA_API_CONFIGS[newIdx < entry.idx ? newIdx : newIdx + 1];
													});
													OLLAMA_API_CONFIGS = newConfig;
													updateOllamaHandler();
												},
												addConnectionButton
											)}
									/>
								{/if}
							</div>
						</div>
					{:else}
						<div class="text-xs text-base-500 dark:text-base-400">
							{$i18n.t('No results found')}
						</div>
					{/each}
				</div>

				<div class="-mx-1">
					<button
						class="flex w-full items-center justify-between gap-2 rounded-md px-1 py-1.5 text-start text-xs font-normal text-base-600 focus-visible:outline focus-visible:outline-2 dark:text-base-400"
						type="button"
						aria-expanded={showAdvanced}
						on:click={() => (showAdvanced = !showAdvanced)}
					>
						<span>{$i18n.t('Advanced')}</span>
						<ChevronRight
							className={`size-3 text-base-400 transition-transform ${showAdvanced ? 'rotate-90' : ''}`}
						/>
					</button>

					{#if showAdvanced}
						<div class="flex flex-col gap-2 pb-2 ps-4 pe-1 pt-1">
							<AdminSettingRow
								label={$i18n.t('settings.admin.connections.openaiApi.label')}
								description={$i18n.t('settings.admin.connections.openaiApi.description')}
								let:labelId
							>
								<Switch
									bind:state={ENABLE_OPENAI_API}
									on:change={async () => {
										updateOpenAIHandler();
									}}
									ariaLabelledbyId={labelId}
								/>
							</AdminSettingRow>
							<AdminSettingRow
								label={$i18n.t('settings.admin.connections.ollamaApi.label')}
								description={$i18n.t('settings.admin.connections.ollamaApi.description')}
								let:labelId
							>
								<Switch
									bind:state={ENABLE_OLLAMA_API}
									on:change={async () => {
										updateOllamaHandler();
									}}
									ariaLabelledbyId={labelId}
								/>
							</AdminSettingRow>
						</div>
					{/if}
				</div>
			</AdminSettingSection>

			{#if $config?.features?.enable_runtimes}
				<AdminSettingSection title={$i18n.t('Runtimes')}>
					<span slot="badge" class="ms-1"><ExperimentalBadge /></span>
					<div class="flex w-full items-center gap-2">
						<div class="min-w-0 flex-1 text-xs text-base-500 dark:text-base-400">
							{$i18n.t('Model servers Open WebUI installs on this server or over SSH.')}
						</div>
						<button
							class="relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0"
							type="button"
							aria-label={$i18n.t('Add Runtime')}
							title={$i18n.t('Add Runtime')}
							on:click={() => (showAddRuntimeModal = true)}
						>
							<Plus className="size-3.5" />
						</button>
					</div>

					<div class="flex flex-col gap-2">
						{#each runtimes as runtime (runtime.id)}
							{@const ready = runtime.status === 'ready'}
							{@const enabled = runtime.enabled ?? true}
							<div class="group/setting-row flex w-full items-center gap-2 text-xs">
								<div
									class="flex size-5 shrink-0 items-center justify-center rounded-md bg-base-100 text-base-500 dark:bg-base-850 dark:text-base-400"
									class:opacity-50={!enabled}
								>
									<Server className="size-3" />
								</div>
								<div class="min-w-0 flex-1" class:opacity-50={!enabled}>
									<div class="flex min-w-0 flex-wrap items-center gap-1.5">
										<button
											type="button"
											class="max-w-full truncate bg-transparent text-start text-base-800 outline-hidden transition-colors duration-150 group-hover/setting-row:text-base-900 disabled:cursor-default dark:text-base-200 dark:group-hover/setting-row:text-white"
											disabled={!ready || (runtime.type === 'ollama' && !connectionOf(runtime))}
											on:click={() => {
												selectedRuntime = runtime;
												openRuntimeModels(runtime);
											}}>{runtime.name}</button
										>
										<span
											class="max-w-full shrink-0 truncate rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
											>{runtime.ssh
												? `${runtime.ssh.username}@${runtime.ssh.host}`
												: $i18n.t('This server')}</span
										>
										{#if runtime.build}
											<span
												class="max-w-full shrink-0 truncate rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
												>{runtime.build}</span
											>
										{/if}
										{#if runtime.version}
											<span
												class="max-w-full shrink-0 truncate rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
												>{runtime.version}</span
											>
										{/if}
										<span
											class="max-w-full shrink-0 truncate rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
											>:{runtime.port}</span
										>
										{#if runtime.status === 'installing'}
											<span
												class="max-w-full shrink-0 truncate rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
												>{$i18n.t('Installing')}</span
											>
										{:else if runtime.status === 'error'}
											<span
												class="max-w-full shrink-0 truncate rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
												>{$i18n.t('Failed')}</span
											>
										{/if}
									</div>
									{#if runtime.status === 'error' && runtime.error}
										<div class="mt-0.5 line-clamp-2 break-words text-base-500 dark:text-base-400">
											{runtime.error}
										</div>
									{/if}
								</div>

								<div class="flex shrink-0 items-center gap-1">
									{#if runtimeBusy === runtime.id || runtime.status === 'installing'}
										<Spinner className="size-3" />
									{/if}
									<Dropdown closeOnSelect align="end">
										<button
											class="self-center rounded-lg bg-transparent p-1 transition hover:bg-base-100 dark:hover:bg-base-850"
											type="button"
											aria-label={$i18n.t('More Options')}
										>
											<EllipsisHorizontal className="size-3.5" />
										</button>
										<div slot="content">
											<DropdownMenu className="min-w-[10.625rem] shadow-sm">
												{#if ready}
													<button
														class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] disabled:pointer-events-none disabled:opacity-40 hover:text-base-900 dark:hover:text-base-100"
														type="button"
														disabled={runtimeBusy !== '' ||
															(runtime.type === 'ollama' && !connectionOf(runtime))}
														on:click={() => {
															selectedRuntime = runtime;
															openRuntimeModels(runtime);
														}}
													>
														<Cube className="size-3.5" />
														{$i18n.t('Models')}
													</button>
													<button
														class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] disabled:pointer-events-none disabled:opacity-40 hover:text-base-900 dark:hover:text-base-100"
														type="button"
														disabled={runtimeBusy !== ''}
														on:click={() => updateRuntimeHandler(runtime)}
													>
														<ArrowUpCircle className="size-3.5" />
														{$i18n.t('Update')}
													</button>
												{/if}
												{#if ready && enabled}
													<button
														class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] disabled:pointer-events-none disabled:opacity-40 hover:text-base-900 dark:hover:text-base-100"
														type="button"
														disabled={runtimeBusy !== ''}
														on:click={async () => {
															if (
																await runtimeAction(runtime, () =>
																	restartRuntime(getAccessToken(), runtime.id)
																)
															)
																toast.success($i18n.t('Runtime restarted'));
														}}
													>
														<ArrowPath className="size-3.5" />
														{$i18n.t('Restart')}
													</button>
												{/if}
												{#if connectionOf(runtime)}
													<button
														class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] disabled:pointer-events-none disabled:opacity-40 hover:text-base-900 dark:hover:text-base-100"
														type="button"
														on:click={() => {
															runtimeConnection = connectionOf(runtime);
															showRuntimeConnection = true;
														}}
													>
														<Cog6 className="size-3.5" />
														{$i18n.t('Connection')}
													</button>
												{/if}
												{#if runtime.root}
													<button
														class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] disabled:pointer-events-none disabled:opacity-40 hover:text-base-900 dark:hover:text-base-100"
														type="button"
														on:click={() => {
															selectedRuntime = runtime;
															showRuntimeLogs = true;
															followRuntimeLogs(runtime);
														}}
													>
														<CommandLine className="size-3.5" />
														{$i18n.t('Logs')}
													</button>
												{/if}
												<button
													class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] disabled:pointer-events-none disabled:opacity-40 hover:text-base-900 dark:hover:text-base-100"
													type="button"
													disabled={runtimeBusy !== '' || runtime.status === 'installing'}
													on:click={() => {
														selectedRuntime = runtime;
														showRemoveRuntime = true;
													}}
												>
													<GarbageBin className="size-3.5" />
													{$i18n.t('Remove')}
												</button>
											</DropdownMenu>
										</div>
									</Dropdown>
									<Tooltip content={enabled ? $i18n.t('Enabled') : $i18n.t('Disabled')}>
										<Switch
											state={enabled}
											disabled={!ready || runtimeBusy !== ''}
											ariaLabel={$i18n.t('Enabled')}
											on:change={(e) => toggleRuntime(runtime, e.detail)}
										/>
									</Tooltip>
								</div>
							</div>
						{:else}
							<div class="text-xs text-base-500 dark:text-base-400">
								{$i18n.t('No runtimes yet.')}
							</div>
						{/each}
					</div>
				</AdminSettingSection>
			{/if}
		{:else}
			<div class="flex h-full justify-center">
				<div class="my-auto">
					<Spinner className="size-5" />
				</div>
			</div>
		{/if}
	</div>

	<div class="flex justify-end pt-3 text-sm font-normal">
		<button
			class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
			type="submit"
		>
			{$i18n.t('Save')}
		</button>
	</div>
</form>
