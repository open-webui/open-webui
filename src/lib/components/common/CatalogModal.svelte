<script lang="ts">
	import { getContext } from 'svelte';
	const i18n = getContext('i18n');

	import { mobile } from '$lib/stores';
	import Modal from '$lib/components/common/Modal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	// A searchable list from a catalog.openwebui.com feed: Search providers, Search connectors.
	export let show = false;
	export let title = '';
	export let emptyText = '';
	export let load: () => Promise<any[]> = async () => [];
	export let subtitle: (item: any) => string = () => '';
	export let tooltip: (item: any) => string = () => '';
	export let badge: (item: any) => string = () => '';
	// May be async; the row shows a spinner until it resolves, then the dialog closes.
	export let onSelect: (item: any) => any = () => {};

	let items: any[] | null = null;
	let error = '';
	let loading = false;
	let query = '';
	let selecting: string | null = null;
	let brokenLogos = new Set<string>();

	const loadItems = async () => {
		loading = true;
		error = '';
		items = await load().catch((e) => {
			error = `${e}`;
			return null;
		});
		loading = false;
	};

	const select = async (item: any) => {
		if (selecting) return;
		selecting = item.id;
		try {
			await onSelect(item);
		} finally {
			selecting = null;
		}
		show = false;
	};

	$: if (show) {
		query = '';
		loadItems();
	}

	$: filtered = (items ?? []).filter((item) =>
		`${item.name} ${item.id} ${subtitle(item)}`.toLowerCase().includes(query.trim().toLowerCase())
	);
</script>

<Modal ariaLabel={title} size="md" bind:show className="bg-base-0 dark:bg-base-900 rounded-3xl">
	<div class="flex flex-col dark:text-base-200">
		<div class="flex justify-between px-4 pt-3 pb-1 dark:text-base-100">
			<div class="self-center text-sm font-medium">{title}</div>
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
				autofocus={!$mobile}
			/>
		</div>

		<div class="sr-only" aria-live="polite" aria-atomic="true">
			{#if error}
				{error}
			{:else if query.trim() && !loading}
				{filtered.length === 0
					? $i18n.t('No results found')
					: filtered.length === 1
						? $i18n.t('1 item')
						: $i18n.t('{{count}} items', { count: filtered.length })}
			{/if}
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
						on:click={loadItems}
					>
						{$i18n.t('Retry')}
					</button>
				</div>
			{:else if filtered.length === 0}
				<div class="flex h-full items-center justify-center text-xs text-base-500">
					{emptyText}
				</div>
			{:else}
				{#each filtered as item (item.id)}
					<button
						class="flex w-full items-center gap-2 rounded-xl px-2 py-1.5 text-start text-xs hover:text-base-900 disabled:opacity-60 dark:hover:text-base-100"
						type="button"
						title={tooltip(item)}
						disabled={selecting !== null}
						on:click={() => select(item)}
					>
						{#if selecting === item.id}
							<Spinner className="size-4 shrink-0" />
						{:else if item.logo_url && !brokenLogos.has(item.id)}
							<!-- Single-colour (black) logos are inverted in dark mode; colour ones are shown as they are. -->
							<img
								src={item.logo_url}
								alt=""
								class="size-4 shrink-0 {item.logo_monochrome ? 'dark:invert' : ''}"
								loading="lazy"
								on:error={() => (brokenLogos = new Set([...brokenLogos, item.id]))}
							/>
						{:else}
							<span
								class="flex size-4 shrink-0 items-center justify-center rounded bg-base-100 text-[0.625rem] font-medium uppercase text-base-500 dark:bg-base-850 dark:text-base-400"
								aria-hidden="true">{item.name.charAt(0)}</span
							>
						{/if}
						<span class="max-w-[45%] shrink-0 truncate">{item.name}</span>
						<span class="min-w-0 flex-1 truncate text-xs text-base-400 dark:text-base-500">
							{subtitle(item)}
						</span>
						{#if badge(item)}
							<span class="shrink-0 text-xs text-base-500">{badge(item)}</span>
						{/if}
					</button>
				{/each}
			{/if}
		</div>
	</div>
</Modal>
