<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { onDestroy, onMount, tick, getContext } from 'svelte';

	import { decodeString } from '$lib/utils';
	import { searchKnowledgeBases, searchKnowledgeFilesById } from '$lib/apis/knowledge';

	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Database from '$lib/components/icons/Database.svelte';
	import DocumentPage from '$lib/components/icons/DocumentPage.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Loader from '$lib/components/common/Loader.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import SearchInput from './SearchInput.svelte';

	const i18n = getContext('i18n');

	export let onSelect = (e) => {};

	let loaded = false;
	let selectedIdx = 0;
	let query = '';

	let selectedItem = null;

	let selectedFileItemsPage = 1;

	let selectedFileItems = null;
	let selectedFileItemsTotal = null;

	let selectedFileItemsLoading = false;
	let selectedFileAllItemsLoaded = false;
	let selectedFileRequestId = 0;

	$: if (selectedItem) {
		initSelectedFileItems();
	}

	const initSelectedFileItems = async () => {
		selectedFileRequestId += 1;
		selectedFileItemsPage = 1;
		selectedFileItems = null;
		selectedFileItemsTotal = null;
		selectedFileAllItemsLoaded = false;
		selectedFileItemsLoading = false;
		await tick();
		await getSelectedFileItemsPage(selectedFileRequestId);
	};

	const loadMoreSelectedFileItems = async () => {
		if (selectedFileAllItemsLoaded) return;
		selectedFileItemsPage += 1;
		await getSelectedFileItemsPage(selectedFileRequestId);
	};

	const getSelectedFileItemsPage = async (activeRequestId = selectedFileRequestId) => {
		if (!selectedItem) return;
		selectedFileItemsLoading = true;

		const res = await searchKnowledgeFilesById(
			getAccessToken(),
			selectedItem.id,
			query.trim() || null,
			null,
			null,
			null,
			selectedFileItemsPage
		).catch(() => {
			return null;
		});
		if (activeRequestId !== selectedFileRequestId) return res;

		if (res) {
			selectedFileItemsTotal = res.total;
			const pageItems = res.items;

			if ((pageItems ?? []).length === 0) {
				selectedFileAllItemsLoaded = true;
			} else {
				selectedFileAllItemsLoaded = false;
			}

			if (selectedFileItems) {
				const existingIds = new Set(selectedFileItems.map((item) => item.id));
				const newItems = pageItems.filter((item) => !existingIds.has(item.id));
				selectedFileItems = [...selectedFileItems, ...newItems];
			} else {
				selectedFileItems = pageItems;
			}
		}

		selectedFileItemsLoading = false;
		return res;
	};

	let page = 1;
	let items = [];
	let total = null;

	let itemsLoading = false;
	let resultsMessage = '';
	let allItemsLoaded = false;
	let initialized = false;
	let searchedQuery = '';
	let searchDebounceTimer: ReturnType<typeof setTimeout>;
	let requestId = 0;

	// Only re-run the search when the query actually changes. Flipping `initialized`
	// after the initial load would otherwise trigger a second, identical request.
	$: if (initialized && query !== searchedQuery) {
		scheduleSearch();
	}

	const scheduleSearch = () => {
		clearTimeout(searchDebounceTimer);
		searchDebounceTimer = setTimeout(init, 200);
	};

	const init = async () => {
		requestId += 1;
		searchedQuery = query;
		reset();
		selectedItem = null;
		await tick();
		await getItemsPage(requestId);
	};

	const reset = () => {
		page = 1;
		items = [];
		total = null;
		allItemsLoaded = false;
		itemsLoading = false;
	};

	const loadMoreItems = async () => {
		if (allItemsLoaded) return;
		page += 1;
		await getItemsPage(requestId);
	};

	const getItemsPage = async (activeRequestId = requestId) => {
		itemsLoading = true;
		const res = await searchKnowledgeBases(
			getAccessToken(),
			query.trim() || null,
			null,
			page
		).catch(() => {
			return null;
		});
		if (activeRequestId !== requestId) return res;

		if (res) {
			total = res.total;
			const pageItems = res.items;

			if (items) {
				const existingIds = new Set(items.map((item) => item.id));
				const newItems = pageItems.filter((item) => !existingIds.has(item.id));
				items = [...items, ...newItems];
			} else {
				items = pageItems;
			}

			// The response reports the full count, so the end of the list is known without
			// probing for an empty page - otherwise a list shorter than one page would
			// immediately request the next one.
			allItemsLoaded = (pageItems ?? []).length === 0 || items.length >= (total ?? 0);
		}

		itemsLoading = false;
		resultsMessage = query.trim() && items.length === 0 ? $i18n.t('No knowledge bases found.') : '';
		return res;
	};

	onMount(async () => {
		await init();
		await tick();
		loaded = true;
		initialized = true;
	});

	onDestroy(() => {
		clearTimeout(searchDebounceTimer);
	});
</script>

{#if loaded}
	<div class="flex min-h-0 flex-1 flex-col gap-0.5 overflow-hidden">
		<div class="sr-only" aria-live="polite" aria-atomic="true">{resultsMessage}</div>
		<SearchInput bind:value={query} placeholder={$i18n.t('Search Knowledge')} />

		<div
			role={items.length ? 'menu' : undefined}
			aria-label={$i18n.t('Knowledge')}
			class="min-h-0 flex-1 overflow-y-auto overflow-x-hidden scrollbar-thin"
		>
			{#if items.length === 0 && itemsLoading}
				<div class="py-4.5">
					<Spinner />
				</div>
			{:else if items.length === 0}
				<div class="py-4 text-center text-sm text-base-500 dark:text-base-400">
					{$i18n.t('No knowledge bases found.')}
				</div>
			{:else}
				{#each items as item, idx (item.id)}
					<div
						class=" h-[1.6875rem] px-2 rounded-xl w-full text-start flex justify-between items-center text-[0.8125rem] font-normal hover:bg-base-50/40 hover:text-base-900 dark:hover:bg-base-800/40 dark:hover:text-base-100 {idx ===
						selectedIdx
							? ' bg-base-50/40 dark:bg-base-800/40 dark:text-base-100 selected-command-option-button'
							: ''}"
					>
						<button
							class="w-full flex-1"
							type="button"
							on:click={() => {
								onSelect({
									type: 'collection',
									...item
								});
							}}
							on:mousemove={() => {
								selectedIdx = idx;
							}}
							on:mouseleave={() => {
								if (idx === 0) {
									selectedIdx = -1;
								}
							}}
							data-selected={idx === selectedIdx}
						>
							<div
								class="w-full text-start text-base-1000 dark:text-base-100 flex items-center gap-1"
							>
								<Tooltip content={$i18n.t('Knowledge Base')} placement="top">
									<Database className="size-3.5" />
								</Tooltip>

								<Tooltip
									content={item.description || decodeString(item?.name)}
									placement="top-start"
									className="flex flex-1 min-w-0"
								>
									<div class="line-clamp-1 flex-1 text-[0.8125rem]">
										{decodeString(item?.name)}
									</div>
								</Tooltip>
							</div>
						</button>

						<Tooltip content={$i18n.t('Show Files')} placement="top">
							<button
								aria-label={$i18n.t('Show Files')}
								aria-expanded={selectedItem?.id === item.id}
								type="button"
								class=" ms-2 opacity-50 hover:opacity-100 transition"
								on:click={() => {
									if (selectedItem && selectedItem.id === item.id) {
										selectedItem = null;
									} else {
										selectedItem = item;
									}
								}}
							>
								{#if selectedItem && selectedItem.id === item.id}
									<ChevronDown className="size-3" />
								{:else}
									<ChevronRight className="size-3" />
								{/if}
							</button>
						</Tooltip>
					</div>

					{#if selectedItem && selectedItem.id === item.id}
						<div class="ps-3 mb-1 flex flex-col gap-0.5">
							{#if selectedFileItems === null && selectedFileItemsTotal === null}
								<div class=" py-1 flex justify-center">
									<Spinner className="size-3" />
								</div>
							{:else if selectedFileItemsTotal === 0}
								<div class=" text-xs text-base-500 dark:text-base-400 italic py-0.5 px-2">
									{$i18n.t('No files in this knowledge base.')}
								</div>
							{:else}
								{#each selectedFileItems as file, fileIdx (file.id)}
									<button
										class=" h-[1.6875rem] px-2 rounded-xl w-full text-start flex justify-between items-center text-[0.8125rem] font-normal hover:bg-base-50/40 hover:text-base-900 dark:hover:bg-base-800/40 dark:hover:text-base-100"
										type="button"
										on:click={() => {
											console.log(file);
											onSelect({
												type: 'file',
												name: file?.meta?.name,
												...file
											});
										}}
									>
										<div class=" flex items-center gap-1.5">
											<Tooltip content={$i18n.t('File')} placement="top">
												<DocumentPage className="size-3.5" />
											</Tooltip>

											<Tooltip content={decodeString(file?.meta?.name)} placement="top-start">
												<div class="line-clamp-1 flex-1 text-[0.8125rem]">
													{decodeString(file?.meta?.name)}
												</div>
											</Tooltip>
										</div>
									</button>
								{/each}

								{#if !selectedFileAllItemsLoaded && !selectedFileItemsLoading}
									<Loader
										on:visible={async (e) => {
											if (!selectedFileItemsLoading) {
												await loadMoreSelectedFileItems();
											}
										}}
									>
										<div
											class="w-full flex justify-center py-4 text-xs animate-pulse items-center gap-2"
										>
											<Spinner className=" size-3" />
											<div class=" ">{$i18n.t('Loading...')}</div>
										</div>
									</Loader>
								{/if}
							{/if}
						</div>
					{/if}
				{/each}

				{#if !allItemsLoaded}
					<Loader
						on:visible={(e) => {
							if (!itemsLoading) {
								loadMoreItems();
							}
						}}
					>
						<div class="w-full flex justify-center py-4 text-xs animate-pulse items-center gap-2">
							<Spinner className=" size-4" />
							<div class=" ">{$i18n.t('Loading...')}</div>
						</div>
					</Loader>
				{/if}
			{/if}
		</div>
	</div>
{:else}
	<div class="py-4.5">
		<Spinner />
	</div>
{/if}
