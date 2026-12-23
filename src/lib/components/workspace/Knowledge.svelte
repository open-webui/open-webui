<script lang="ts">
	import { v4 as uuidv4 } from 'uuid';
	import { getAccessToken } from '$lib/stores/session';
	import { withListFocus } from '$lib/utils/listFocus';
	import type { WorkspaceContext } from '$lib/types';
	import { getPageContext } from '$lib/utils/page';
	const { goto } = getPageContext();

	import CommentsDropdown from '$lib/components/comments/CommentsDropdown.svelte';
	import type { CommentsRequest } from '$lib/components/comments/CommentsPanel.svelte';
	let listElement: HTMLElement;
	let searchInput: HTMLInputElement;
	let comments: CommentsRequest | null = null;
	import WorkspaceAccessModal from './common/WorkspaceAccessModal.svelte';
	let accessModal: WorkspaceAccessModal;
	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	dayjs.extend(relativeTime);

	import { toast } from 'svelte-sonner';
	import { onMount, getContext, tick, onDestroy } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';

	const i18n = getContext<Writable<i18nType>>('i18n');
	const { workspaceCounts } = getContext<WorkspaceContext>('workspace');

	import { WEBUI_NAME, user } from '$lib/stores';
	import {
		deleteKnowledgeById,
		getKnowledgeOwners,
		searchKnowledgeBases,
		exportKnowledgeById
	} from '$lib/apis/knowledge';

	import { capitalizeFirstLetter } from '$lib/utils';
	import { announce } from '$lib/utils/announce';

	import DeleteConfirmDialog from '../common/ConfirmDialog.svelte';
	import ItemMenu from './Knowledge/ItemMenu.svelte';
	import KnowledgeEditor from './Knowledge/KnowledgeEditor.svelte';
	import Badge from '../common/Badge.svelte';
	import ChevronDown from '../icons/ChevronDown.svelte';
	import ChevronUp from '../icons/ChevronUp.svelte';
	import Modal from '../common/Modal.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import Spinner from '../common/Spinner.svelte';
	import Tooltip from '../common/Tooltip.svelte';
	import FilterMenu, {
		workspaceSections,
		type WorkspaceFilters
	} from '$lib/components/workspace/common/FilterMenu.svelte';
	import FilterChips from '$lib/components/workspace/common/FilterChips.svelte';
	import SplitCreateButton from '$lib/components/common/SplitCreateButton.svelte';
	import ProfilePreview from '$lib/components/channel/Messages/Message/ProfilePreview.svelte';
	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import XMark from '../icons/XMark.svelte';
	import Loader from '../common/Loader.svelte';

	type KnowledgeListItem = {
		id: string;
		name: string;
		description?: string;
		updated_at: number;
		file_count?: number;
		write_access?: boolean;
		meta?: any;
		user?: {
			name?: string;
			email?: string;
		};
	};

	export let showCreateOnMount = false;
	export let createModalCloseHref = '';

	let loaded = false;
	let showDeleteConfirm = false;
	let showCreateModal = false;

	let selectedItem: KnowledgeListItem | null = null;

	let page = 1;
	let query = '';
	let searchDebounceTimer: ReturnType<typeof setTimeout>;
	let searchController: AbortController;
	let owners: { id: string; name: string }[] = [];
	let filters: WorkspaceFilters = { viewOption: '', permission: '', owners: [], tags: [] };
	// $i18n.t('All Sources')
	let sourceOption = '';
	let filterMenu: FilterMenu;
	$: filterSections = [
		...workspaceSections($i18n, $user?.id, filters, owners, null, (change) => {
			filters = { ...filters, ...change };
		}),
		{
			label: $i18n.t('Source'),
			icon: 'plug',
			value: sourceOption,
			items: [
				{ value: 'local', label: $i18n.t('Local') },
				{ value: 'external', label: $i18n.t('Connected') }
			],
			onChange: (value: string) => {
				sourceOption = value;
				localStorage.workspaceKnowledgeSourceOption = value;
			}
		}
	];
	$: hasFilters = Boolean(
		query || filters.viewOption || filters.permission || filters.owners.length || sourceOption
	);

	let sortKey = 'updated_at';
	let sortDirection = 'desc';

	let items: KnowledgeListItem[] | null = null;
	let total: number | null = null;

	let allItemsLoaded = false;
	let itemsLoading = false;

	$: createActions = [
		{
			id: 'knowledge-new',
			label: $i18n.t('Create'),
			onClick: () => {
				showCreateModal = true;
			}
		}
	];

	const handleSearchInput = () => {
		searchController?.abort();
		itemsLoading = true;
		clearTimeout(searchDebounceTimer);
		searchDebounceTimer = setTimeout(() => {
			init();
		}, 300);
	};

	onDestroy(() => {
		searchController?.abort();
		clearTimeout(searchDebounceTimer);
	});

	$: if (
		loaded &&
		filters !== undefined &&
		sourceOption !== undefined &&
		sortKey !== undefined &&
		sortDirection !== undefined
	) {
		init();
	}

	const sortOrderId = `sort-order-${uuidv4()}`;

	const setSortKey = (key: string) => {
		if (sortKey === key) {
			sortDirection = sortDirection === 'asc' ? 'desc' : 'asc';
		} else {
			sortKey = key;
			sortDirection = key === 'updated_at' ? 'desc' : 'asc';
		}
		announce(sortDirection === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending'));
	};

	const reset = () => {
		page = 1;
		allItemsLoaded = false;
		itemsLoading = false;
	};

	const loadMoreItems = async () => {
		if (allItemsLoaded) return;
		page += 1;
		await getItemsPage();
	};

	const init = async () => {
		if (!loaded) return;

		reset();
		getKnowledgeOwners(getAccessToken())
			.then((res) => (owners = res))
			.catch(() => {});
		await getItemsPage();
	};

	const getItemsPage = async () => {
		clearTimeout(searchDebounceTimer);
		searchController?.abort();
		searchController = new AbortController();
		const { signal } = searchController;

		itemsLoading = true;
		const res = await searchKnowledgeBases(
			getAccessToken(),
			query,
			filters.viewOption,
			page,
			sourceOption,
			sortKey,
			sortDirection,
			signal,
			filters.owners,
			filters.permission
		).catch(() => {
			return [];
		});

		if (signal.aborted) return;

		if (res) {
			console.log(res);
			total = res.total;
			workspaceCounts.update((counts) => ({ ...counts, knowledge: total }));
			const pageItems: KnowledgeListItem[] = res.items ?? [];

			if ((pageItems ?? []).length === 0) {
				allItemsLoaded = true;
			} else {
				allItemsLoaded = false;
			}

			if (items && page > 1) {
				const existingIds = new Set(items.map((item) => item.id));
				const newItems = pageItems.filter((item) => !existingIds.has(item.id));
				items = [...items, ...newItems];
			} else {
				items = pageItems;
			}
		}

		itemsLoading = false;
		return res;
	};

	const deleteHandler = async (item: KnowledgeListItem | null) => {
		if (!item) return;

		const res = await deleteKnowledgeById(getAccessToken(), item.id).catch((e) => {
			toast.error(`${e}`);
		});

		if (res) {
			toast.success($i18n.t('Knowledge deleted successfully.'));
			await init();
		}
	};

	const closeCreateModal = async () => {
		showCreateModal = false;

		if (createModalCloseHref) {
			await goto(createModalCloseHref);
		}
	};

	const exportHandler = async (item: KnowledgeListItem) => {
		try {
			const blob = await exportKnowledgeById(getAccessToken(), item.id);
			if (blob) {
				const url = URL.createObjectURL(blob);
				const a = document.createElement('a');
				a.href = url;
				a.download = `${item.name}.zip`;
				document.body.appendChild(a);
				a.click();
				document.body.removeChild(a);
				URL.revokeObjectURL(url);
				toast.success($i18n.t('Knowledge exported successfully'));
			}
		} catch (e) {
			toast.error(`${e}`);
		}
	};

	const openKnowledge = (item: KnowledgeListItem) => {
		if (item?.meta?.document) {
			toast.error(
				$i18n.t(
					'Only collections can be edited, create a new knowledge base to edit/add documents.'
				)
			);
			return;
		}

		goto(`/workspace/knowledge/${item.id}`);
	};

	const shouldIgnoreRowClick = (target: EventTarget | null) => {
		return target instanceof Element && !!target.closest('button, a, input, [role="menu"]');
	};

	const getKnowledgeMetaPreview = (item: KnowledgeListItem) => {
		const fileCount =
			item.file_count !== undefined
				? item.file_count === 1
					? $i18n.t('1 file')
					: $i18n.t('{{count}} files', { count: item.file_count })
				: null;

		if (!item?.meta) return [fileCount, item.description].filter(Boolean).join(' · ');

		if (item.meta.source === 'external') {
			return [
				fileCount,
				item.meta.external?.provider,
				item.meta.external?.source?.name,
				item.meta.external?.auth_mode,
				item.description
			]
				.filter(Boolean)
				.join(' · ');
		}

		const metadata = Object.entries(item.meta)
			.filter(([, value]) => value !== null && value !== undefined && value !== '')
			.map(([key, value]) => {
				if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
					return `${key}: ${value}`;
				}

				return key;
			})
			.join(' · ');

		return [fileCount, metadata, item.description].filter(Boolean).join(' · ');
	};

	onMount(async () => {
		filters = { ...filters, viewOption: localStorage?.workspaceViewOption || '' };
		sourceOption = localStorage?.workspaceKnowledgeSourceOption || '';
		loaded = true;
		await tick();

		if (items === null && !itemsLoading) {
			await init();
		}

		if (showCreateOnMount) {
			showCreateModal = true;
		}
	});
	import PageTitle from '$lib/components/common/PageTitle.svelte';
</script>

<WorkspaceAccessModal bind:this={accessModal} resourceType="knowledge" onUpdated={init} />

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={$i18n.t('Knowledge') + ' / ' + $WEBUI_NAME} />

<h1 class="sr-only">{$i18n.t('Knowledge')}</h1>

{#if loaded && items !== null && total !== null}
	<DeleteConfirmDialog
		bind:show={showDeleteConfirm}
		on:confirm={() => selectedItem && withListFocus(listElement, selectedItem, deleteHandler)}
	/>

	<Modal bind:show={showCreateModal} size="md" ariaLabel={$i18n.t('Create a knowledge base')}>
		<KnowledgeEditor
			modal={true}
			onBack={() => {
				closeCreateModal();
			}}
		/>
	</Modal>

	<div bind:this={listElement} class="space-y-0">
		<div class="flex h-8 w-full items-center gap-2 pb-1">
			<div class="sr-only" aria-live="polite" aria-atomic="true">
				{#if hasFilters && total !== null}
					{total === 0
						? $i18n.t('No knowledge found')
						: total === 1
							? $i18n.t('1 item')
							: $i18n.t('{{count}} items', { count: total })}
				{/if}
			</div>
			<!-- The same search as the Tasks and Chats lists. -->
			<label
				class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
			>
				<Icon name="search" class="size-3.5 shrink-0" />
				<input
					bind:this={searchInput}
					class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
					data-focus-fallback
					bind:value={query}
					on:input={handleSearchInput}
					aria-label={$i18n.t('Search Knowledge')}
					placeholder={$i18n.t('Search Knowledge')}
				/>
				{#if query}
					<button
						type="button"
						class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
						aria-label={$i18n.t('Clear search')}
						on:mousedown|preventDefault
						on:click={() => {
							query = '';
							handleSearchInput();
							searchInput?.focus();
						}}
					>
						<XMark className="size-3" strokeWidth="2" />
					</button>
				{/if}
			</label>

			<div class="flex shrink-0 items-center gap-1">
				<FilterMenu bind:this={filterMenu} sections={filterSections} />
				<SplitCreateButton actions={createActions} />
			</div>
		</div>

		<FilterChips
			sections={filterSections}
			onOpen={() => filterMenu?.open()}
			onClear={() => filterMenu?.focus()}
		/>

		{#if items !== null && total !== null}
			{#if (items ?? []).length !== 0}
				<div class="@container">
					<div
						class="grid grid-cols-[minmax(0,1fr)_9rem_8rem_9.5rem] items-center gap-x-4 px-2 @max-[48rem]:grid-cols-[minmax(0,1fr)_7rem_9.5rem] @max-[48rem]:gap-x-3 @max-[36rem]:grid-cols-[minmax(0,1fr)_auto] @max-[36rem]:gap-x-2 min-h-6 text-xs text-base-500 dark:text-base-400"
					>
						<span id={sortOrderId} hidden
							>{sortDirection === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending')}</span
						>
						<button
							class="flex min-w-0 flex-1 items-center gap-1 py-0.5 text-start"
							type="button"
							on:click={() => setSortKey('name')}
							aria-describedby={sortKey === 'name' ? sortOrderId : undefined}
						>
							{$i18n.t('Name')}
							{#if sortKey === 'name'}
								{#if sortDirection === 'asc'}
									<ChevronUp className="size-2" />
								{:else}
									<ChevronDown className="size-2" />
								{/if}
							{/if}
						</button>

						<div class="@max-[48rem]:hidden">{$i18n.t('Owner')}</div>

						<button
							class="@max-[36rem]:hidden flex min-w-0 items-center gap-1 py-0.5 text-start"
							type="button"
							on:click={() => setSortKey('updated_at')}
							aria-describedby={sortKey === 'updated_at' ? sortOrderId : undefined}
						>
							{$i18n.t('Updated at')}
							{#if sortKey === 'updated_at'}
								{#if sortDirection === 'asc'}
									<ChevronUp className="size-2" />
								{:else}
									<ChevronDown className="size-2" />
								{/if}
							{/if}
						</button>
						<span class="sr-only">{$i18n.t('Actions')}</span>
					</div>

					<div class="grid gap-y-0.5">
						{#each items as item}
							{@const metaPreview = getKnowledgeMetaPreview(item)}
							<div
								class="grid grid-cols-[minmax(0,1fr)_9rem_8rem_9.5rem] items-center gap-x-4 px-2 @max-[48rem]:grid-cols-[minmax(0,1fr)_7rem_9.5rem] @max-[48rem]:gap-x-3 @max-[36rem]:grid-cols-[minmax(0,1fr)_auto] @max-[36rem]:gap-x-2 min-h-12 rounded-lg py-1.5 hover:bg-base-1000/[0.03] dark:hover:bg-base-0/[0.03] group cursor-pointer text-start"
								role="presentation"
								on:click={(e) => {
									if (shouldIgnoreRowClick(e.target)) return;
									openKnowledge(item);
								}}
							>
								<div class="flex min-w-0 flex-1 items-center gap-1 overflow-hidden">
									<div class="flex min-w-0 flex-1 flex-col overflow-hidden">
										<div class="flex min-w-0 items-center gap-2 overflow-hidden">
											<div class="flex min-w-0 flex-1 items-center gap-2 overflow-hidden">
												<Tooltip
													content={item?.description ?? item.name}
													className="min-w-0"
													placement="top-start"
												>
													{#if !item?.meta?.document}
														<a
															href={`/workspace/knowledge/${item.id}`}
															class="focus-ring block truncate rounded text-[0.8125rem] leading-5 text-base-800 group-hover:underline focus-visible:underline dark:text-base-200"
															>{item.name}</a
														>
													{:else}
														<span
															class="block truncate text-[0.8125rem] leading-5 text-base-800 group-hover:underline dark:text-base-200"
															>{item.name}</span
														>
													{/if}
												</Tooltip>
												{#if !item?.write_access || item?.meta?.source === 'external'}
													<Badge type="subtle" content={$i18n.t('Read Only')} />
												{/if}

												{#if item?.meta?.source === 'external'}
													<Badge
														type="muted"
														content={item?.meta?.external?.provider ?? $i18n.t('Connected')}
													/>
												{/if}
											</div>
										</div>

										<div class="mt-0.5 min-w-0">
											{#if metaPreview}
												<Tooltip content={metaPreview} className="min-w-0" placement="top-start">
													<div class="truncate text-xs leading-4 text-base-500 dark:text-base-400">
														{metaPreview}
													</div>
												</Tooltip>
											{/if}
										</div>
									</div>
								</div>

								<div class="@max-[48rem]:hidden min-w-0 text-xs text-base-600 dark:text-base-400">
									<ProfilePreview
										user={item?.user ?? null}
										side="bottom"
										className="w-full min-w-0"
									>
										<span class="flex w-full min-w-0 items-center gap-2">
											<ProfileImage
												src={item?.user?.id
													? `/api/v1/users/${item.user.id}/profile/image`
													: '/user.png'}
												className="size-5 shrink-0 rounded-full!"
											/>
											<span class="min-w-0 truncate">
												{capitalizeFirstLetter(
													item?.user?.name ?? item?.user?.email ?? $i18n.t('Deleted User')
												)}
											</span>
										</span>
									</ProfilePreview>
								</div>
								<Tooltip
									content={dayjs(item.updated_at * 1000)
										.locale($i18n.language)
										.format('LLLL')}
									className="@max-[36rem]:hidden min-w-0"
								>
									<div class="shrink-0 truncate text-xs leading-5 text-base-500 dark:text-base-400">
										{dayjs(item.updated_at * 1000)
											.locale($i18n.language)
											.fromNow()}
									</div>
								</Tooltip>
								<div class="flex min-w-0 items-center justify-end gap-1.5">
									<CommentsDropdown
										bind:view={comments}
										showResource
										className="flex size-6 shrink-0 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
										resource={{ resource_type: 'knowledge', resource_id: item.id }}
									/>
									{#if item?.write_access}
										<div class="flex shrink-0 flex-row items-center self-center">
											<ItemMenu
												onComment={(request) => (comments = request)}
												resourceId={item.id}
												accessHandler={$user?.permissions?.sharing?.knowledge ||
												$user?.role === 'admin'
													? () => accessModal.open(item.id)
													: null}
												onExport={$user?.role === 'admin'
													? () => {
															exportHandler(item);
														}
													: null}
												on:delete={() => {
													selectedItem = item;
													showDeleteConfirm = true;
												}}
											/>
										</div>
									{/if}
								</div>
							</div>
						{/each}
					</div>
				</div>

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
			{:else}
				<div class="flex w-full flex-col items-center justify-center py-16 pb-24">
					<div class="max-w-sm text-center text-base-900 dark:text-base-100">
						<div class="mb-1.5 text-sm">
							{hasFilters ? $i18n.t('No knowledge found') : $i18n.t('No knowledge yet')}
						</div>
						<div class="text-center text-xs leading-5 text-base-500">
							{hasFilters
								? $i18n.t('Try adjusting your search or filter to find what you are looking for.')
								: $i18n.t('Items you create or that are shared with you will appear here.')}
						</div>
					</div>
				</div>
			{/if}
		{:else}
			<div class="w-full h-full flex justify-center items-center py-10">
				<Spinner className="size-4" />
			</div>
		{/if}
	</div>
{:else}
	<div class="w-full h-full flex justify-center items-center">
		<Spinner className="size-5" />
	</div>
{/if}
