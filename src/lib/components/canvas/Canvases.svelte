<script lang="ts">
	import type i18nType from '$lib/i18n';
	import type { AppLayoutContext, LibraryContext } from '$lib/types';
	import { getContext, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';
	import dayjs from '$lib/dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';

	import { WEBUI_NAME, user } from '$lib/stores';
	import { getPageContext } from '$lib/utils/page';
	import {
		createCanvas,
		deleteCanvasById,
		getCanvasOwners,
		searchCanvases,
		type Canvas
	} from '$lib/apis/canvases';

	import PageTitle from '$lib/components/common/PageTitle.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Pagination from '$lib/components/common/Pagination.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import { capitalizeFirstLetter, formatDateDetails, formatShortDate } from '$lib/utils';
	import { groupNotes } from '$lib/components/notes/utils';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import FilterMenu, {
		workspaceSections,
		type WorkspaceFilters
	} from '$lib/components/workspace/common/FilterMenu.svelte';
	import FilterChips from '$lib/components/workspace/common/FilterChips.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';

	dayjs.extend(relativeTime);

	const i18n: typeof i18nType = getContext('i18n');
	const { goto, active } = getPageContext();
	const { libraryCounts } = getContext<LibraryContext>('library');

	const iconButton =
		'relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0';

	// The search endpoint's page size.
	const PER_PAGE = 60;

	let canvases: Canvas[] | null = null;
	let total = 0;
	let page = 1;
	let query = '';
	let searchInput: HTMLInputElement;
	let searchTimer: ReturnType<typeof setTimeout>;
	let deleteTarget: Canvas | null = null;
	let showDeleteConfirm = false;

	// The same filter menu and sortable columns as the Workspace lists; canvases have no tags.
	let owners: { id: string; name: string }[] = [];
	let filters: WorkspaceFilters = { viewOption: '', permission: '', owners: [], tags: [] };
	let filterMenu: FilterMenu;
	$: filterSections = workspaceSections($i18n, $user?.id, filters, owners, null, (change) => {
		filters = { ...filters, ...change };
		page = 1;
	});
	$: hasFilters = Boolean(
		query || filters.viewOption || filters.permission || filters.owners.length
	);

	let sortKey: 'name' | 'updated_at' = 'updated_at';
	let sortDirection: 'asc' | 'desc' = 'desc';
	const setSortKey = (key: typeof sortKey) => {
		if (sortKey === key) sortDirection = sortDirection === 'asc' ? 'desc' : 'asc';
		else {
			sortKey = key;
			sortDirection = key === 'updated_at' ? 'desc' : 'asc';
		}
		page = 1;
	};

	// As the note list does: a canvas opens in its own tab beside the list, or here when there are no tabs.
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');
	const open = (href: string) =>
		appLayout?.openPageTab ? appLayout.openPageTab({ href, label: '' }) : goto(href);

	const load = async () => {
		const res = await searchCanvases(localStorage.token, {
			query,
			page,
			view_option: filters.viewOption,
			permission: filters.permission,
			owner_ids: filters.owners,
			order_by: sortKey,
			direction: sortDirection
		}).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (res) {
			canvases = res.items;
			total = res.total;
			if (!hasFilters) libraryCounts.update((counts) => ({ ...counts, canvases: total }));
			owners = await getCanvasOwners(localStorage.token).catch(() => owners);
		}
	};

	$: if ($active && page && filters && sortKey && sortDirection) load();

	const onSearch = () => {
		clearTimeout(searchTimer);
		searchTimer = setTimeout(() => (page === 1 ? load() : (page = 1)), 300);
	};

	const create = async () => {
		const canvas = await createCanvas(localStorage.token, $i18n.t('Untitled canvas')).catch(
			(error) => {
				toast.error(`${error}`);
				return null;
			}
		);
		if (canvas) open(`/canvases/${canvas.id}`);
	};

	const remove = async (canvas: Canvas) => {
		const ok = await deleteCanvasById(localStorage.token, canvas.id).catch((error) => {
			toast.error(`${error}`);
			return false;
		});
		if (ok) await load();
	};

	onDestroy(() => clearTimeout(searchTimer));
</script>

<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
<PageTitle title={$i18n.t('Canvas') + ' / ' + $WEBUI_NAME} />

<ConfirmDialog
	bind:show={showDeleteConfirm}
	title={$i18n.t('Delete canvas?')}
	on:confirm={() => deleteTarget && remove(deleteTarget)}
>
	<div class="text-sm text-base-500 truncate">
		{$i18n.t('This will delete')} <span class="font-normal">{deleteTarget?.title}</span>.
	</div>
</ConfirmDialog>

<div class="space-y-0">
	<div class="flex h-8 w-full items-center gap-2 pb-1">
		<div class="sr-only" aria-live="polite" aria-atomic="true">
			{#if hasFilters && canvases !== null}
				{total === 0
					? $i18n.t('No results found')
					: total === 1
						? $i18n.t('1 item')
						: $i18n.t('{{count}} items', { count: total })}
			{/if}
		</div>
		<label
			class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
		>
			<Icon name="search" size={14} class="shrink-0" />
			<input
				bind:this={searchInput}
				class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
				data-focus-fallback
				bind:value={query}
				on:input={onSearch}
				on:keydown={(event) => {
					if (event.key === 'Escape' && query) {
						query = '';
						onSearch();
					}
				}}
				aria-label={$i18n.t('Search canvases')}
				placeholder={$i18n.t('Search canvases')}
				maxlength="500"
			/>
			{#if query}
				<button
					type="button"
					class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
					aria-label={$i18n.t('Clear search')}
					on:mousedown|preventDefault
					on:click={() => {
						query = '';
						onSearch();
						searchInput?.focus();
					}}
				>
					<XMark className="size-3" strokeWidth="2" />
				</button>
			{/if}
		</label>

		<div class="flex shrink-0 items-center gap-1">
			<FilterMenu bind:this={filterMenu} sections={filterSections} />
			<Tooltip content={$i18n.t('New canvas')}>
				<button
					type="button"
					class={iconButton}
					aria-label={$i18n.t('New canvas')}
					on:click={create}
				>
					<Plus className="size-3.5" strokeWidth="2" />
				</button>
			</Tooltip>
		</div>
	</div>

	<FilterChips
		sections={filterSections}
		onOpen={() => filterMenu?.open()}
		onClear={() => filterMenu?.focus()}
	/>

	{#if canvases === null}
		<div class="w-full h-full flex justify-center items-center my-16 mb-24">
			<Spinner className="size-5" />
		</div>
	{:else if canvases.length === 0}
		<div class="flex min-h-[calc(100dvh-13rem)] w-full flex-col items-center justify-center">
			<div class="max-w-sm text-center text-base-900 dark:text-base-100">
				<div class="mb-1.5 text-sm">
					{hasFilters ? $i18n.t('No results found') : $i18n.t('No canvases yet')}
				</div>
				<div class="text-center text-xs leading-5 text-base-500">
					{hasFilters
						? $i18n.t('Try adjusting your search or filter to find what you are looking for.')
						: $i18n.t(
								'Draw boxes, arrows and sketches with your team and your models, on one shared whiteboard.'
							)}
				</div>
			</div>
		</div>
	{:else}
		<!-- Laid out like the note list: a quiet header, rows grouped by when they changed. -->
		<div class="@container h-full my-1">
			<div
				class="flex w-full items-center gap-2 px-2 pb-2 text-xs text-base-400 dark:text-base-600"
			>
				<div class="flex min-w-0 flex-1 items-center">
					<button
						class="flex min-w-0 items-center gap-1 py-0.5 text-start"
						type="button"
						on:click={() => setSortKey('name')}
					>
						{$i18n.t('Title')}
						{#if sortKey === 'name'}
							{#if sortDirection === 'asc'}
								<ChevronUp className="size-2" />
							{:else}
								<ChevronDown className="size-2" />
							{/if}
						{/if}
					</button>
				</div>
				<button
					class="flex shrink-0 items-center justify-end gap-1 py-0.5 text-end"
					type="button"
					on:click={() => setSortKey('updated_at')}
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
			</div>

			{#each groupNotes(canvases) as [timeRange, group], idx (timeRange)}
				<div class="w-full px-2 pb-1 text-xs text-base-500 dark:text-base-500">
					{$i18n.t(timeRange)}
				</div>
				<ul
					class="{idx < groupNotes(canvases).length - 1 ? 'mb-3' : ''} flex flex-col gap-y-0.5"
					aria-label={$i18n.t(timeRange)}
				>
					{#each group as canvas (canvas.id)}
						<!-- svelte-ignore a11y_click_events_have_key_events a11y_no_noninteractive_element_interactions -->
						<li
							data-canvas-item
							class="group flex min-h-8 w-full cursor-pointer items-center gap-2 rounded-xl px-2 py-[0.375rem] text-start transition hover:bg-base-50 focus-within:bg-base-50 dark:hover:bg-base-900 dark:focus-within:bg-base-900"
							on:click={(e) => {
								if (e.target instanceof Element && e.target.closest('a, button, [role="menu"]'))
									return;
								open(`/canvases/${canvas.id}`);
							}}
						>
							<div class="flex min-w-0 flex-1 items-center gap-2">
								<Tooltip content={canvas.title} className="min-w-0" placement="top-start">
									<a
										href={`/canvases/${canvas.id}`}
										dir="auto"
										class="focus-ring block h-[1.25rem] truncate rounded text-[0.8125rem] leading-5 text-base-800 group-hover:underline focus-visible:underline dark:text-base-200"
										on:click|preventDefault={() => open(`/canvases/${canvas.id}`)}>{canvas.title}</a
									>
								</Tooltip>
							</div>

							<div class="ms-2 flex shrink-0 items-center justify-end gap-3">
								<div
									class="hidden max-w-44 shrink-0 truncate text-end text-[0.6875rem] leading-5 text-base-500 dark:text-base-500 md:block"
								>
									<span class="flex min-w-0 max-w-44 items-center gap-1.75">
										<ProfileImage
											src={canvas.user?.id
												? `/api/v1/users/${canvas.user.id}/profile/image`
												: '/user.png'}
											className="size-4 shrink-0 rounded-full!"
										/>
										<span class="min-w-0 max-w-24 truncate">
											{capitalizeFirstLetter(canvas.user?.name ?? $i18n.t('Deleted User'))}
										</span>
									</span>
								</div>

								<!-- The menu takes the date's place on hover, so nothing shifts. -->
								<div class="date-slot relative flex w-14 shrink-0 items-center justify-end">
									<Tooltip
										as="span"
										className="row-date flex shrink-0"
										placement="top-end"
										content={formatDateDetails(canvas.updated_at / 1000000000, $i18n.language)}
									>
										<time
											class="w-14 text-end text-[0.6875rem] whitespace-nowrap tabular-nums text-base-400 dark:text-base-500"
											datetime={dayjs(canvas.updated_at / 1000000).toISOString()}
											>{formatShortDate(canvas.updated_at / 1000000000, $i18n.language)}</time
										>
									</Tooltip>
									{#if canvas.user_id === $user?.id || $user?.role === 'admin'}
										<div class="row-menu absolute inset-y-0 end-0 flex items-center">
											<Dropdown align="end" closeOnSelect>
												<button
													class="flex size-5 shrink-0 items-center justify-center rounded-lg text-base-400 transition hover:text-base-700 dark:text-base-500 dark:hover:text-base-200"
													type="button"
													aria-label={$i18n.t('More')}
												>
													<EllipsisHorizontal className="size-3.5" />
												</button>
												<DropdownMenu slot="content" className="w-40">
													<button
														type="button"
														on:click={() => {
															deleteTarget = canvas;
															showDeleteConfirm = true;
														}}
													>
														<GarbageBin className="size-3.5" />
														<span class="flex-1 text-start">{$i18n.t('Delete')}</span>
													</button>
												</DropdownMenu>
											</Dropdown>
										</div>
									{/if}
								</div>
							</div>
						</li>
					{/each}
				</ul>
			{/each}
		</div>

		{#if total > PER_PAGE}
			<div class="flex justify-center mt-4 mb-2">
				<Pagination bind:page count={total} perPage={PER_PAGE} />
			</div>
		{/if}
	{/if}
</div>

<style>
	/* As in the note list: the menu replaces the date on hover or focus; touch shows the menu. */
	@media (hover: hover) {
		.date-slot .row-menu {
			opacity: 0;
			pointer-events: none;
		}
		:global([data-canvas-item]:hover) .date-slot .row-menu,
		:global([data-canvas-item]:focus-within) .date-slot .row-menu {
			opacity: 1;
			pointer-events: auto;
		}
		:global([data-canvas-item]:hover) .date-slot :global(.row-date),
		:global([data-canvas-item]:focus-within) .date-slot :global(.row-date) {
			opacity: 0;
		}
	}
</style>
