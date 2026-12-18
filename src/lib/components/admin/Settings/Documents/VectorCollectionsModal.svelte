<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { mobile } from '$lib/stores';
	import { getVectorCollection, getVectorCollections } from '$lib/apis/retrieval';

	import Modal from '$lib/components/common/Modal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Loader from '$lib/components/common/Loader.svelte';
	import FilterMenu, {
		type FilterSection
	} from '$lib/components/workspace/common/FilterMenu.svelte';
	import FilterChips from '$lib/components/workspace/common/FilterChips.svelte';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import Database from '$lib/components/icons/Database.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	const i18n: any = getContext('i18n');

	export let show = false;

	type Collection = { name: string; type: string | null; label: string | null };
	type Chunk = { id: string; text: string; metadata: Record<string, unknown> | null };

	let collections: { vector_db: string; supported: boolean; items: Collection[] } | null = null;
	let query = '';
	let searchInput: HTMLInputElement;
	let filterMenu: FilterMenu;
	let types: string[] = [];
	let sources: string[] = [];

	// The sidebar lists collections until one is opened, then that collection's chunks
	let selected: Collection | null = null;
	let chunks: { items: Chunk[]; page: number; has_more: boolean } | null = null;
	let selectedChunk: Chunk | null = null;
	let chunksLoading = false;

	const openCollection = async (collection: Collection) => {
		selected = collection;
		chunks = null;
		selectedChunk = null;
		query = '';
		sources = [];
		const res = await getVectorCollection(getAccessToken(), collection.name).catch((error) => {
			toast.error(`${error}`);
			return { items: [], has_more: false };
		});
		// Going back before the response arrives drops it
		if (selected === collection) {
			chunks = { items: res.items, page: 1, has_more: res.has_more };
			selectedChunk = res.items[0] ?? null;
		}
	};

	const loadMoreChunks = async () => {
		if (!selected || !chunks?.has_more || chunksLoading) return;
		const collection = selected;
		const page = chunks.page + 1;
		chunksLoading = true;
		const res = await getVectorCollection(getAccessToken(), collection.name, page).catch(
			(error) => {
				toast.error(`${error}`);
				return null;
			}
		);
		chunksLoading = false;
		if (selected !== collection || !chunks) return;
		if (!res) {
			chunks = { ...chunks, has_more: false };
			return;
		}
		// Pages are read without a stable order on some backends, so skip ids already shown
		const ids = new Set(chunks.items.map((chunk) => chunk.id));
		chunks = {
			items: [...chunks.items, ...res.items.filter((chunk: Chunk) => !ids.has(chunk.id))],
			page,
			has_more: res.has_more
		};
	};

	const closeCollection = async () => {
		selected = null;
		chunks = null;
		selectedChunk = null;
		query = '';
		sources = [];
		await tick();
		if (!$mobile) searchInput?.focus();
	};

	const loadCollections = async () => {
		collections = null;
		selected = null;
		chunks = null;
		selectedChunk = null;
		query = '';
		types = [];
		sources = [];
		collections = await getVectorCollections(getAccessToken()).catch((error) => {
			toast.error(`${error}`);
			return { vector_db: '', supported: true, items: [] };
		});
	};

	$: if (show) loadCollections();

	const TYPES = ['knowledge', 'file', 'memory', 'web_search', 'web', 'unlinked'];
	const typeOf = (collection: Collection) => collection.type ?? 'unlinked';
	const typeLabel = (type: string) =>
		({
			knowledge: $i18n.t('Knowledge'),
			file: $i18n.t('File'),
			memory: $i18n.t('Memory'),
			web_search: $i18n.t('Web Search'),
			web: $i18n.t('Web page')
		})[type] ?? $i18n.t('Unlinked');
	const kindOf = (collection: Collection) => typeLabel(typeOf(collection));

	const formatValue = (value: unknown) =>
		typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value);

	const sourceOf = (chunk: Chunk) => {
		const source = chunk.metadata?.name ?? chunk.metadata?.source;
		return source ? formatValue(source) : chunk.id;
	};

	const matches = (text: string) => text.toLowerCase().includes(query.toLowerCase());

	$: filteredCollections = (collections?.items ?? []).filter(
		(collection) =>
			(!types.length || types.includes(typeOf(collection))) &&
			matches(`${collection.name} ${collection.label ?? ''} ${kindOf(collection)}`)
	);
	// Numbered by position in the collection, so a search keeps each chunk's number
	$: filteredChunks = (chunks?.items ?? [])
		.map((chunk, idx) => ({ chunk, number: idx + 1 }))
		.filter(
			({ chunk }) =>
				(!sources.length || sources.includes(sourceOf(chunk))) &&
				matches(`${sourceOf(chunk)} ${chunk.text ?? ''}`)
		);

	// Only the types present and the sources of the chunks loaded so far
	$: filterSections = (
		selected
			? [
					{
						label: $i18n.t('Source'),
						icon: 'page',
						value: sources,
						items: [...new Set((chunks?.items ?? []).map(sourceOf))].map((source) => ({
							value: source,
							label: source
						})),
						search: $i18n.t('Find sources…'),
						onChange: (value: string | string[]) => (sources = value as string[])
					}
				]
			: [
					{
						label: $i18n.t('Type'),
						icon: 'grid',
						value: types,
						items: TYPES.filter((type) =>
							(collections?.items ?? []).some((collection) => typeOf(collection) === type)
						).map((type) => ({ value: type, label: typeLabel(type) })),
						onChange: (value: string | string[]) => (types = value as string[])
					}
				]
	) satisfies FilterSection[];
	$: selectedNumber = selectedChunk ? (chunks?.items.indexOf(selectedChunk) ?? -1) + 1 : 0;

	// Matches the Settings modal's tab buttons
	const activeClass = (active: boolean) =>
		active
			? 'text-base-900 dark:text-base-0 bg-base-1000/[0.035] dark:bg-base-0/[0.045]'
			: 'text-base-700 hover:text-base-900 dark:text-base-300 dark:hover:text-base-100';
</script>

<Modal
	ariaLabel={$i18n.t('Vector Database')}
	size="xl"
	className="bg-base-0 dark:bg-base-900 rounded-3xl overflow-hidden"
	bind:show
>
	<div class="flex h-[70dvh] min-h-0 flex-col md:flex-row">
		<div
			class="flex h-2/5 min-h-0 shrink-0 flex-col border-b border-base-50 dark:border-base-850/30 md:h-auto md:w-1/3 md:border-b-0 md:border-e md:bg-base-50 md:dark:bg-base-950"
		>
			{#if selected}
				<div class="m-1 mt-2 shrink-0">
					<button
						class="flex w-full items-center gap-1.5 h-7 px-2 rounded-lg text-xs text-base-600 dark:text-base-400 hover:text-base-900 dark:hover:text-base-100 transition-colors duration-75"
						type="button"
						on:click={closeCollection}
					>
						<span class="flex size-3.5 shrink-0 items-center justify-center">
							<ChevronLeft className="size-3" strokeWidth="2" />
						</span>
						<span>{$i18n.t('Collections')}</span>
					</button>
				</div>

				<div class="min-w-0 px-4 pt-1 pb-2 dark:text-base-100">
					<h1 class="truncate text-sm font-medium" title={selected.name}>
						{selected.label ?? selected.name}
					</h1>
					<div class="truncate text-xs text-base-500">
						{kindOf(selected)}{selected.label ? ` · ${selected.name}` : ''}
					</div>
				</div>
			{:else}
				<div class="flex items-baseline gap-1.5 px-4 pt-3 pb-2 dark:text-base-100">
					<h1 class="text-sm font-medium">{$i18n.t('Vector Database')}</h1>
					{#if collections?.vector_db}
						<span class="text-xs text-base-500">{collections.vector_db}</span>
					{/if}
				</div>
			{/if}

			<div class="flex min-w-0 items-center gap-1.5 px-4 pb-2">
				<Search className="size-3.5 shrink-0 text-base-400 dark:text-base-600" />
				<div class="sr-only" aria-live="polite" aria-atomic="true">
					{#if query && collections !== null}
						{filteredCollections.length === 0
							? $i18n.t('No results found')
							: filteredCollections.length === 1
								? $i18n.t('1 item')
								: $i18n.t('{{count}} items', { count: filteredCollections.length })}
					{/if}
				</div>
				<input
					bind:this={searchInput}
					class="min-w-0 flex-1 bg-transparent py-0.5 text-xs text-base-700 outline-hidden placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700"
					bind:value={query}
					aria-label={selected ? $i18n.t('Search Chunks') : $i18n.t('Search Collections')}
					placeholder={$i18n.t('Search')}
					maxlength="500"
				/>
				{#if query}
					<button
						class="shrink-0 rounded-lg p-0.5 text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
						type="button"
						aria-label={$i18n.t('Clear search')}
						on:click={() => {
							query = '';
							searchInput?.focus();
						}}
					>
						<XMark className="size-3" strokeWidth="2" />
					</button>
				{/if}
				<FilterMenu bind:this={filterMenu} sections={filterSections} />
			</div>

			<div class="px-3">
				<FilterChips
					sections={filterSections}
					onOpen={() => filterMenu?.open()}
					onClear={() => filterMenu?.focus()}
				/>
			</div>

			<div class="min-h-0 flex-1 overflow-y-auto scrollbar-hover px-2 pb-2">
				{#if selected}
					{#if chunks === null}
						<div class="flex min-h-20 items-center justify-center">
							<Spinner className="size-5" />
						</div>
					{:else if filteredChunks.length === 0}
						<div class="px-2 py-4 text-xs text-base-500 dark:text-base-400">
							{query ? $i18n.t('No results found') : $i18n.t('This collection has no chunks.')}
						</div>
					{:else}
						<div role="listbox" aria-label={$i18n.t('Chunks')} class="flex flex-col gap-0.5">
							{#each filteredChunks as { chunk, number } (chunk.id)}
								<button
									type="button"
									role="option"
									aria-selected={selectedChunk === chunk}
									class="flex w-full shrink-0 flex-col gap-0.5 rounded-lg px-2 py-1.5 text-start text-xs transition-colors duration-75 {activeClass(
										selectedChunk === chunk
									)}"
									on:click={() => {
										selectedChunk = chunk;
									}}
								>
									<div class="flex w-full min-w-0 items-baseline gap-1.5">
										<span class="shrink-0 tabular-nums text-base-500 dark:text-base-400"
											>{number}</span
										>
										<span class="min-w-0 flex-1 truncate">{sourceOf(chunk)}</span>
										<span
											class="shrink-0 tabular-nums text-[0.6875rem] text-base-500 dark:text-base-400"
											>{$i18n.t('{{COUNT}} chars', { COUNT: chunk.text?.length ?? 0 })}</span
										>
									</div>
									<div class="line-clamp-2 text-base-500 dark:text-base-400">{chunk.text}</div>
								</button>
							{/each}
						</div>
					{/if}

					{#if chunks?.has_more && !query && !sources.length}
						<Loader on:visible={loadMoreChunks}>
							<div class="flex w-full items-center justify-center gap-2 py-1 text-xs animate-pulse">
								<Spinner className="size-4" />
								<div>{$i18n.t('Loading...')}</div>
							</div>
						</Loader>
					{/if}
				{:else if collections === null}
					<div class="flex min-h-20 items-center justify-center">
						<Spinner className="size-5" />
					</div>
				{:else if !collections.supported}
					<div class="px-2 py-4 text-xs text-base-500 dark:text-base-400">
						{$i18n.t("Listing collections isn't supported for {{VECTOR_DB}}.", {
							VECTOR_DB: collections.vector_db
						})}
					</div>
				{:else if filteredCollections.length === 0}
					<div class="px-2 py-4 text-xs text-base-500 dark:text-base-400">
						{query ? $i18n.t('No results found') : $i18n.t('No collections found')}
					</div>
				{:else}
					<div class="flex flex-col">
						{#each filteredCollections as collection (collection.name)}
							<button
								type="button"
								title={collection.name}
								class="flex w-full items-center gap-1.5 h-7 px-2 shrink-0 rounded-lg text-xs text-start transition-colors duration-75 {activeClass(
									false
								)}"
								on:click={() => openCollection(collection)}
							>
								<Database className="size-3.5 shrink-0" strokeWidth="1.5" />
								<span class="min-w-0 flex-1 truncate">{collection.label ?? collection.name}</span>
								<span class="shrink-0 text-[0.6875rem] text-base-500 dark:text-base-400"
									>{kindOf(collection)}</span
								>
							</button>
						{/each}
					</div>
				{/if}
			</div>
		</div>

		<div class="flex min-h-0 min-w-0 flex-1 flex-col">
			<div class="flex items-start justify-between gap-2 px-5 pt-3 pb-2 dark:text-base-100">
				<div class="min-w-0">
					{#if selectedChunk}
						<h2 class="truncate text-sm font-medium">{sourceOf(selectedChunk)}</h2>
						<div class="text-xs text-base-500 tabular-nums">
							{$i18n.t('Chunk {{NUMBER}}', { NUMBER: selectedNumber })}
						</div>
					{/if}
				</div>
				<button
					class="shrink-0 rounded-lg py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200"
					aria-label={$i18n.t('Close')}
					type="button"
					on:click={() => {
						show = false;
					}}
				>
					<XMark className="size-4" />
				</button>
			</div>

			<div class="min-h-0 flex-1 overflow-y-auto scrollbar-hover px-5 pb-5 dark:text-base-200">
				{#if selectedChunk}
					<dl
						class="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 border-b border-base-50 pb-4 text-xs dark:border-base-850/30"
					>
						<dt class="text-base-500 dark:text-base-400">id</dt>
						<dd class="break-all text-base-700 dark:text-base-300">{selectedChunk.id}</dd>
						{#each Object.entries(selectedChunk.metadata ?? {}) as [key, value] (key)}
							<dt class="text-base-500 dark:text-base-400">{key}</dt>
							<dd class="break-all text-base-700 dark:text-base-300">{formatValue(value)}</dd>
						{/each}
					</dl>

					<pre
						class="mt-4 text-sm dark:text-base-400 whitespace-pre-line">{selectedChunk.text}</pre>
				{:else if !selected && collections && collections.items.length > 0}
					<div
						class="flex h-full items-center justify-center text-xs text-base-500 dark:text-base-400"
					>
						{$i18n.t('Select a collection')}
					</div>
				{/if}
			</div>
		</div>
	</div>
</Modal>
