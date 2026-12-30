<script lang="ts">
	import { getContext, tick } from 'svelte';
	const i18n = getContext('i18n');

	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { WEBUI_BASE_URL } from '$lib/constants';
	import Switch from '$lib/components/common/Switch.svelte';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import Cog6 from '$lib/components/icons/Cog6.svelte';
	import AddConnectionModal from '$lib/components/AddConnectionModal.svelte';

	import { connect } from 'socket.io-client';

	export let onDelete = () => {};
	export let onSubmit = () => {};

	export let pipeline = false;

	export let url = '';
	export let key = '';
	export let config: Record<string, any> = {};

	// Same labels as the provider choice in the connection dialog.
	const providerLabels: Record<string, string> = {
		azure: 'Azure OpenAI',
		'llama.cpp': 'llama.cpp',
		lmstudio: 'LM Studio',
		litellm: 'LiteLLM',
		vllm: 'vLLM',
		openrouter: 'OpenRouter'
	};
	$: provider = config?.provider ?? (config?.azure ? 'azure' : '');

	let showConfigModal = false;
</script>

<AddConnectionModal
	edit
	bind:show={showConfigModal}
	connection={{
		url,
		key,
		config
	}}
	onDelete={() => {
		onDelete();
		showConfigModal = false;
	}}
	onSubmit={(connection) => {
		url = connection.url;
		key = connection.key;
		config = connection.config;
		onSubmit(connection);
	}}
/>

<div class="group/setting-row flex w-full gap-2 items-center text-xs">
	<img
		src={config?.profile_image_url
			? config.profile_image_url.startsWith('/')
				? `${WEBUI_BASE_URL}${config.profile_image_url}`
				: config.profile_image_url
			: `${WEBUI_BASE_URL}/static/favicon.png`}
		alt=""
		class="size-5 shrink-0 rounded-md object-cover"
		class:opacity-50={!(config?.enable ?? true)}
	/>
	<Tooltip
		className="min-w-0 flex-1"
		content={$i18n.t(`WebUI will make requests to "{{url}}/chat/completions"`, {
			url
		})}
		placement="top-start"
	>
		<div class="flex w-full min-w-0 gap-2" class:opacity-50={!(config?.enable ?? true)}>
			<div class="relative min-w-0 flex-1">
				<button
					type="button"
					class="flex min-w-0 flex-wrap items-center gap-1.5 text-start cursor-pointer text-base-800 dark:text-base-200 transition-colors duration-150 group-hover/setting-row:text-base-900 group-focus-within/setting-row:text-base-900 dark:group-hover/setting-row:text-white dark:group-focus-within/setting-row:text-white outline-hidden w-full bg-transparent {pipeline
						? 'pe-8'
						: ''}"
					on:click={() => (showConfigModal = true)}
				>
					{#if config?.name}
						<span class="max-w-full truncate">{config.name}</span>
						<span class="max-w-full truncate text-base-500 dark:text-base-400">{url}</span>
					{:else}
						<span class="min-w-[6rem] max-w-full truncate">{url || $i18n.t('API Base URL')}</span>
					{/if}
					<span
						class="max-w-full shrink-0 truncate rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
						>{$i18n.t('settings.admin.connections.openaiApi.label')}</span
					>
					{#if providerLabels[provider]}
						<span
							class="max-w-full shrink-0 truncate rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
							>{$i18n.t(providerLabels[provider])}</span
						>
					{/if}
					<span
						class="max-w-full shrink-0 truncate rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
						>{config?.api_type === 'responses'
							? $i18n.t('Responses')
							: $i18n.t('Chat Completions')}</span
					>
				</button>

				{#if pipeline}
					<div class=" absolute top-0.5 end-2.5">
						<Tooltip content="Pipelines">
							<svg
								xmlns="http://www.w3.org/2000/svg"
								viewBox="0 0 24 24"
								fill="currentColor"
								class="size-4"
							>
								<path
									d="M11.644 1.59a.75.75 0 0 1 .712 0l9.75 5.25a.75.75 0 0 1 0 1.32l-9.75 5.25a.75.75 0 0 1-.712 0l-9.75-5.25a.75.75 0 0 1 0-1.32l9.75-5.25Z"
								/>
								<path
									d="m3.265 10.602 7.668 4.129a2.25 2.25 0 0 0 2.134 0l7.668-4.13 1.37.739a.75.75 0 0 1 0 1.32l-9.75 5.25a.75.75 0 0 1-.71 0l-9.75-5.25a.75.75 0 0 1 0-1.32l1.37-.738Z"
								/>
								<path
									d="m10.933 19.231-7.668-4.13-1.37.739a.75.75 0 0 0 0 1.32l9.75 5.25c.221.12.489.12.71 0l9.75-5.25a.75.75 0 0 0 0-1.32l-1.37-.738-7.668 4.13a2.25 2.25 0 0 1-2.134-.001Z"
								/>
							</svg>
						</Tooltip>
					</div>
				{/if}
			</div>
		</div>
	</Tooltip>

	<div class="flex shrink-0 gap-1 items-center">
		<Tooltip content={$i18n.t('Configure')} className="self-start">
			<button
				aria-label={$i18n.t('Configure')}
				data-focus-row={url}
				class="self-center p-1 bg-transparent hover:bg-base-100 dark:hover:bg-base-850 rounded-lg transition"
				on:click={() => {
					showConfigModal = true;
				}}
				type="button"
			>
				<Cog6 />
			</button>
		</Tooltip>

		<Tooltip content={(config?.enable ?? true) ? $i18n.t('Enabled') : $i18n.t('Disabled')}>
			<Switch
				bind:state={config.enable}
				ariaLabel={$i18n.t('Enabled')}
				on:change={() => {
					config.enable = config.enable ?? false;
					onSubmit({ url, key, config });
				}}
			/>
		</Tooltip>
	</div>
</div>
