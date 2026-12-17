<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onMount } from 'svelte';
	const i18n: any = getContext('i18n');

	import { user } from '$lib/stores';

	import XMark from '$lib/components/icons/XMark.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import { getOllamaConfig } from '$lib/apis/ollama';
	import { getOpenAIConfig } from '$lib/apis/openai';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import ManageOllama from './Manage/ManageOllama.svelte';
	import ManageMultipleProviderModels from './Manage/ManageMultipleProviderModels.svelte';

	export let show = false;

	type ProviderConnection = {
		idx: number;
		url: string;
		provider: string;
		config: Record<string, any>;
	};
	const MANAGEMENT_PROVIDERS = new Set(['llama.cpp', 'lmstudio']);

	let selected: '' | 'ollama' | 'provider' | null = null;
	let ollamaConfig: any = null;
	let providerConnections: ProviderConnection[] = [];
	let ollamaIdx = 0;

	$: hasOllamaManagement =
		ollamaConfig?.ENABLE_OLLAMA_API && (ollamaConfig?.OLLAMA_BASE_URLS ?? []).length > 0;
	$: hasProviderManagement = providerConnections.length > 0;

	onMount(async () => {
		if ($user?.role === 'admin') {
			let openaiConfig: any = null;
			await Promise.all([
				(async () => {
					ollamaConfig = await getOllamaConfig(getAccessToken());
				})(),
				(async () => {
					openaiConfig = await getOpenAIConfig(getAccessToken());
				})()
			]);

			providerConnections = openaiConfig?.ENABLE_OPENAI_API
				? (openaiConfig.OPENAI_API_BASE_URLS ?? [])
						.map((url: string, idx: number) => ({
							idx,
							url,
							provider:
								(
									openaiConfig.OPENAI_API_CONFIGS?.[idx] ??
									openaiConfig.OPENAI_API_CONFIGS?.[String(idx)] ??
									openaiConfig.OPENAI_API_CONFIGS?.[url] ??
									{}
								)?.provider ?? '',
							config:
								openaiConfig.OPENAI_API_CONFIGS?.[idx] ??
								openaiConfig.OPENAI_API_CONFIGS?.[String(idx)] ??
								openaiConfig.OPENAI_API_CONFIGS?.[url] ??
								{}
						}))
						.filter((connection: ProviderConnection) =>
							MANAGEMENT_PROVIDERS.has(connection.provider)
						)
				: [];

			const hasOllama =
				ollamaConfig?.ENABLE_OLLAMA_API && (ollamaConfig?.OLLAMA_BASE_URLS ?? []).length > 0;
			const hasProvider = providerConnections.length > 0;

			if (hasOllama) {
				selected = 'ollama';
				return;
			}

			selected = hasProvider ? 'provider' : '';
		}
	});
</script>

<!-- Ollama gets the two-pane manager; model providers keep the small modal. -->
<Modal
	ariaLabel={$i18n.t('Manage Models')}
	size={selected === 'ollama' ? 'xl' : 'sm'}
	bind:show
	className="bg-base-0 dark:bg-base-900 rounded-3xl {selected === 'ollama'
		? 'overflow-hidden'
		: ''}"
>
	{#if selected === 'ollama'}
		<ManageOllama urlIdx={ollamaIdx} onClose={() => (show = false)}>
			<div slot="header" class="flex flex-col gap-2 px-4 pb-2 pt-3">
				<h1 class="text-sm font-medium dark:text-base-100">{$i18n.t('Manage Models')}</h1>
				{#if hasProviderManagement}
					<SettingsSelect
						bind:value={selected}
						className="w-full"
						placeholder={$i18n.t('Select an engine')}
					>
						<option value="ollama">{$i18n.t('Ollama')}</option>
						<option value="provider">{$i18n.t('Model providers')}</option>
					</SettingsSelect>
				{/if}
				{#if ollamaConfig.OLLAMA_BASE_URLS.length > 1}
					<SettingsSelect
						bind:value={ollamaIdx}
						className="w-full"
						placeholder={$i18n.t('Select an Ollama instance')}
					>
						{#each ollamaConfig.OLLAMA_BASE_URLS as url, idx}
							<option value={idx}>{url}</option>
						{/each}
					</SettingsSelect>
				{/if}
			</div>
		</ManageOllama>
	{:else}
		<div>
			<div class=" flex justify-between dark:text-base-100 px-4 pt-3 pb-1">
				<div class=" text-sm font-medium self-center">
					{$i18n.t('Manage Models')}
				</div>
				<button
					aria-label={$i18n.t('Close')}
					class="self-center rounded-lg py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200 px-0"
					on:click={() => {
						show = false;
					}}
				>
					<XMark className={'size-4'} />
				</button>
			</div>

			<div class="flex flex-col md:flex-row w-full px-3 pb-4 md:space-x-4 dark:text-base-200">
				<div class=" flex flex-col w-full sm:flex-row sm:justify-center sm:space-x-6">
					{#if selected === ''}
						<div class=" py-5 text-base-400 text-xs">
							<div>
								{$i18n.t('No inference engine with management support found')}
							</div>
						</div>
					{:else if selected !== null}
						<div class=" flex w-full flex-col">
							<div class=" px-1.5 py-1">
								{#if hasOllamaManagement && hasProviderManagement}
									<div class="mb-2">
										<SettingsSelect
											bind:value={selected}
											className="w-full"
											placeholder={$i18n.t('Select an engine')}
										>
											<option value="ollama">{$i18n.t('Ollama')}</option>
											<option value="provider">{$i18n.t('Model providers')}</option>
										</SettingsSelect>
									</div>
								{/if}
								{#if selected === 'provider'}
									<ManageMultipleProviderModels connections={providerConnections} />
								{/if}
							</div>
						</div>
					{:else}
						<div class=" py-5">
							<Spinner />
						</div>
					{/if}
				</div>
			</div>
		</div>
	{/if}
</Modal>
