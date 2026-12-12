<script lang="ts">
	import { toast } from 'svelte-sonner';
	import { createEventDispatcher, onMount, getContext } from 'svelte';

	const dispatch = createEventDispatcher();

	import { getOllamaConfig, updateOllamaConfig } from '$lib/apis/ollama';
	import { getOpenAIConfig, updateOpenAIConfig, getOpenAIModels } from '$lib/apis/openai';
	import { getModels as _getModels, getBackendConfig } from '$lib/apis';

	import { config, models, settings, user } from '$lib/stores';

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
	import { catalogLogoImage } from '$lib/utils';

	const i18n: any = getContext('i18n');

	const getModels = async () => {
		const models = await _getModels(localStorage.token, false, true);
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
	// The add menu offers Open Responses-Compatible as its own choice, preselecting the Responses API.
	let addResponsesConnection = false;
	let showProviderCatalogModal = false;
	// A provider picked in Search providers, opened in Add Connection with its URL and API type filled in.
	let catalogConnection: any = null;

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
			enabled: ENABLE_OPENAI_API && (OPENAI_API_CONFIGS?.[idx]?.enable ?? true)
		})),
		...OLLAMA_BASE_URLS.map((url, idx) => ({
			type: 'ollama',
			idx,
			url,
			enabled: ENABLE_OLLAMA_API && (OLLAMA_API_CONFIGS?.[idx]?.enable ?? true)
		}))
	];
	$: visibleConnections = connectionEntries
		.filter((entry) => !typeFilter || entry.type === typeFilter)
		.filter((entry) => !statusFilter || (statusFilter === 'enabled') === entry.enabled)
		.filter((entry) => entry.url.toLowerCase().includes(searchValue.trim().toLowerCase()))
		.sort((a, b) =>
			sortOrder === 'url'
				? a.url.localeCompare(b.url)
				: sortOrder === 'type'
					? a.type.localeCompare(b.type)
					: 0
		);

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

			const res = await updateOpenAIConfig(localStorage.token, {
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

			const res = await updateOllamaConfig(localStorage.token, {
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

	onMount(async () => {
		if ($user?.role === 'admin') {
			let ollamaConfig: any = {};
			let openaiConfig: any = {};

			await Promise.all([
				(async () => {
					ollamaConfig = await getOllamaConfig(localStorage.token);
				})(),
				(async () => {
					openaiConfig = await getOpenAIConfig(localStorage.token);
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
					const res = await getOpenAIModels(localStorage.token, idx);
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
	});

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
	load={async () => (await getConnectionsCatalog(localStorage.token)).providers}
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

				<div class="flex flex-col gap-2">
					{#each visibleConnections as entry (`${entry.type}-${entry.idx}`)}
						<div
							class:opacity-50={entry.type === 'openai' ? !ENABLE_OPENAI_API : !ENABLE_OLLAMA_API}
						>
							{#if entry.type === 'openai'}
								<OpenAIConnection
									bind:url={OPENAI_API_BASE_URLS[entry.idx]}
									bind:key={OPENAI_API_KEYS[entry.idx]}
									bind:config={OPENAI_API_CONFIGS[entry.idx]}
									pipeline={pipelineUrls[entry.url] ? true : false}
									onSubmit={() => {
										updateOpenAIHandler();
									}}
									onDelete={() => {
										OPENAI_API_BASE_URLS = OPENAI_API_BASE_URLS.filter(
											(url, urlIdx) => entry.idx !== urlIdx
										);
										OPENAI_API_KEYS = OPENAI_API_KEYS.filter((key, keyIdx) => entry.idx !== keyIdx);

										let newConfig: any = {};
										OPENAI_API_BASE_URLS.forEach((url, newIdx) => {
											newConfig[newIdx] =
												OPENAI_API_CONFIGS[newIdx < entry.idx ? newIdx : newIdx + 1];
										});
										OPENAI_API_CONFIGS = newConfig;
										updateOpenAIHandler();
									}}
								/>
							{:else}
								<OllamaConnection
									bind:url={OLLAMA_BASE_URLS[entry.idx]}
									bind:config={OLLAMA_API_CONFIGS[entry.idx]}
									idx={entry.idx}
									onSubmit={() => {
										updateOllamaHandler();
									}}
									onDelete={() => {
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
									}}
								/>
							{/if}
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
