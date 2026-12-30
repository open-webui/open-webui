<script lang="ts">
	import { getContext, tick } from 'svelte';
	const i18n = getContext('i18n');

	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { WEBUI_BASE_URL } from '$lib/constants';
	import Switch from '$lib/components/common/Switch.svelte';
	import SensitiveInput from '$lib/components/common/SensitiveInput.svelte';
	import AddConnectionModal from '$lib/components/AddConnectionModal.svelte';

	import Cog6 from '$lib/components/icons/Cog6.svelte';
	import Wrench from '$lib/components/icons/Wrench.svelte';
	import ManageOllamaModal from './ManageOllamaModal.svelte';
	import Download from '$lib/components/icons/Download.svelte';

	export let onDelete = () => {};
	export let onSubmit = () => {};

	export let url = '';
	export let idx = 0;
	export let config: Record<string, any> = {};

	let showManageModal = false;
	let showConfigModal = false;
</script>

<AddConnectionModal
	ollama
	edit
	bind:show={showConfigModal}
	connection={{
		url,
		key: config?.key ?? '',
		config: config
	}}
	onDelete={() => {
		onDelete();
		showConfigModal = false;
	}}
	onSubmit={(connection) => {
		url = connection.url;
		config = { ...connection.config, key: connection.key };
		onSubmit(connection);
	}}
/>

<ManageOllamaModal bind:show={showManageModal} urlIdx={idx} />

<div class="group/setting-row flex w-full items-center gap-1.5 text-xs">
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
		content={$i18n.t(`WebUI will make requests to "{{url}}/api/chat"`, {
			url
		})}
		placement="top-start"
	>
		<button
			type="button"
			class="flex min-w-0 flex-wrap items-center gap-1.5 text-start cursor-pointer text-base-800 dark:text-base-200 transition-colors duration-150 group-hover/setting-row:text-base-900 group-focus-within/setting-row:text-base-900 dark:group-hover/setting-row:text-white dark:group-focus-within/setting-row:text-white w-full bg-transparent outline-hidden"
			class:opacity-50={!(config?.enable ?? true)}
			on:click={() => (showConfigModal = true)}
		>
			{#if config?.name}
				<span class="max-w-full truncate">{config.name}</span>
				<span class="max-w-full truncate text-base-500 dark:text-base-400">{url}</span>
			{:else}
				<span class="min-w-[6rem] max-w-full truncate"
					>{url || $i18n.t('Enter URL (e.g. http://localhost:11434)')}</span
				>
			{/if}
			<span
				class="max-w-full shrink-0 truncate rounded-full bg-base-100 px-1.5 py-0.5 text-[0.625rem] leading-none text-base-500 dark:bg-base-0/6 dark:text-base-400"
				>Ollama</span
			>
		</button>
	</Tooltip>

	<div class="flex shrink-0 gap-1 items-center">
		<Tooltip content={$i18n.t('Manage')} className="self-start">
			<button
				aria-label={$i18n.t('Manage')}
				class="self-center p-1 bg-transparent hover:bg-base-100 dark:hover:bg-base-850 rounded-lg transition"
				on:click={() => {
					showManageModal = true;
				}}
				type="button"
			>
				<Download />
			</button>
		</Tooltip>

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
					onSubmit({ url, key: config?.key ?? '', config });
				}}
			/>
		</Tooltip>
	</div>
</div>
