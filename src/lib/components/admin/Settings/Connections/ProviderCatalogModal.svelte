<script lang="ts">
	import { getContext } from 'svelte';
	const i18n = getContext('i18n');

	import { getConnectionsCatalog } from '$lib/apis/configs';

	import Modal from '$lib/components/common/Modal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	export let show = false;
	export let onSelect: Function = () => {};

	let catalog: any = null;
	let error = '';
	let loading = false;
	let query = '';

	const load = async () => {
		loading = true;
		error = '';
		catalog = await getConnectionsCatalog(localStorage.token).catch((e) => {
			error = `${e}`;
			return null;
		});
		loading = false;
	};

	$: if (show) {
		query = '';
		load();
	}

	$: providers = (catalog?.providers ?? []).filter((provider: any) =>
		`${provider.name} ${provider.id}`.toLowerCase().includes(query.trim().toLowerCase())
	);
</script>

<Modal
	ariaLabel={$i18n.t('settings.admin.connections.searchProviders.label')}
	size="md"
	bind:show
	className="bg-base-0 dark:bg-base-900 rounded-3xl"
>
	<div class="flex flex-col dark:text-base-200">
		<div class="flex justify-between px-4 pt-3 pb-1 dark:text-base-100">
			<div class="self-center text-sm font-medium">
				{$i18n.t('settings.admin.connections.searchProviders.label')}
			</div>
			<button
				aria-label={$i18n.t('Close')}
				class="self-center rounded-lg px-0 py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200"
				type="button"
				on:click={() => (show = false)}
			>
				<XMark className="size-4" />
			</button>
		</div>

		<div class="flex items-center gap-1.5 px-4 pb-2">
			<Search className="size-3.5 shrink-0 text-base-400 dark:text-base-600" />
			<!-- svelte-ignore a11y-autofocus -->
			<input
				class="min-w-0 flex-1 bg-transparent py-0.5 text-xs text-base-700 outline-hidden placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700"
				bind:value={query}
				placeholder={$i18n.t('Search')}
				aria-label={$i18n.t('Search')}
				autofocus
			/>
		</div>

		<div class="h-[28rem] max-h-[60vh] overflow-y-auto px-2 pb-2 scrollbar-hover">
			{#if loading}
				<div class="flex h-full items-center justify-center">
					<Spinner className="size-4" />
				</div>
			{:else if error}
				<div
					class="flex h-full flex-col items-center justify-center gap-2 px-4 text-center text-xs"
				>
					<div class="text-base-500">{error}</div>
					<button
						class="text-base-700 hover:text-base-900 dark:text-base-300 dark:hover:text-base-100"
						type="button"
						on:click={load}
					>
						{$i18n.t('Retry')}
					</button>
				</div>
			{:else if providers.length === 0}
				<div class="flex h-full items-center justify-center text-xs text-base-500">
					{$i18n.t('No providers found')}
				</div>
			{:else}
				{#each providers as provider (provider.id)}
					<button
						class="flex w-full items-center gap-2 rounded-xl px-2 py-1.5 text-left text-xs hover:text-base-900 dark:hover:text-base-100"
						type="button"
						title={provider.base_url}
						on:click={() => {
							show = false;
							onSelect(provider);
						}}
					>
						{#if provider.logo_url}
							<!-- Provider logos are single-colour (black), so they're inverted in dark mode. -->
							<img
								src={provider.logo_url}
								alt=""
								class="size-4 shrink-0 dark:invert"
								loading="lazy"
							/>
						{/if}
						<span class="truncate">{provider.name}</span>
						<span class="min-w-0 flex-1 truncate text-xs text-base-400 dark:text-base-500">
							{new URL(provider.base_url).host}
						</span>
						{#if provider.protocol === 'responses'}
							<span class="shrink-0 text-xs text-base-500">{$i18n.t('Responses')}</span>
						{/if}
					</button>
				{/each}
			{/if}
		</div>
	</div>
</Modal>
