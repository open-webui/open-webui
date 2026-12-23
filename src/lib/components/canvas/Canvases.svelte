<script lang="ts">
	import { v4 as uuidv4 } from 'uuid';
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import type { AppLayoutContext, LibraryContext } from '$lib/types';
	import { getContext, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';
	import dayjs from '$lib/dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';

	import { WEBUI_NAME, canUseFolders, user } from '$lib/stores';
	import { isPinned, pins, refreshPins, togglePin } from '$lib/stores/pins';
	import { refreshFolderChatLists } from '$lib/stores/chatList';
	import { getPageContext } from '$lib/utils/page';
	import {
		createCanvas,
		deleteCanvasById,
		getCanvasOwners,
		searchCanvases,
		updateCanvasFolderId,
		type Canvas,
		type CanvasPreview
	} from '$lib/apis/canvases';

	import PageTitle from '$lib/components/common/PageTitle.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Pagination from '$lib/components/common/Pagination.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import MoveToFolder from '$lib/components/common/MoveToFolder.svelte';
	import ProfileImage from '$lib/components/chat/Messages/ProfileImage.svelte';
	import { capitalizeFirstLetter, formatDateDetails, formatShortDate } from '$lib/utils';
	import { announce } from '$lib/utils/announce';
	import { groupNotes } from '$lib/components/notes/utils';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import FilterMenu, {
		folderSection,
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
	import Pin from '$lib/components/icons/Pin.svelte';
	import PinSlash from '$lib/components/icons/PinSlash.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import AdjustmentsHorizontal from '$lib/components/icons/AdjustmentsHorizontal.svelte';
	import CanvasIcon from '$lib/components/icons/Canvas.svelte';
	import { colorValue } from './elements';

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
	let folderOption: string = localStorage?.libraryFolderOption ?? '';
	// A search covers every folder.
	$: canFilterFolders = $canUseFolders && !query.trim();
	$: folderId = canFilterFolders ? folderOption : '';
	let filterMenu: FilterMenu;
	$: filterSections = [
		...workspaceSections($i18n, $user?.id, filters, owners, null, (change) => {
			filters = { ...filters, ...change };
			page = 1;
		}),
		...(canFilterFolders
			? [
					folderSection($i18n, folderOption, (value) => {
						folderOption = value;
						page = 1;
					})
				]
			: [])
	];
	$: hasFilters = Boolean(
		query || filters.viewOption || filters.permission || filters.owners.length || folderId
	);

	// The layout is the note list's own setting, so Notes and Canvas show the same way.
	let displayOption: string | null = localStorage?.noteDisplayOption ?? null;
	const setDisplayOption = (value: string | null) => {
		displayOption = value;
		if (value) localStorage.noteDisplayOption = value;
		else delete localStorage.noteDisplayOption;
	};
	const menuLabel = 'px-2 pt-1.5 pb-0.5 text-xs text-base-400 dark:text-base-500';

	// The tile's view: everything the preview draws, or nothing for an empty canvas.
	const previewBox = (preview?: CanvasPreview) => {
		const xs = [
			...(preview?.boxes ?? []).flatMap((box) => [box.x, box.x + box.width]),
			...(preview?.lines ?? []).flatMap((line) => line.points.map(([x]) => x))
		];
		const ys = [
			...(preview?.boxes ?? []).flatMap((box) => [box.y, box.y + box.height]),
			...(preview?.lines ?? []).flatMap((line) => line.points.map(([, y]) => y))
		];
		if (!xs.length) return null;
		const [x, y] = [Math.min(...xs), Math.min(...ys)];
		return `${x} ${y} ${Math.max(1, Math.max(...xs) - x)} ${Math.max(1, Math.max(...ys) - y)}`;
	};

	let sortKey: 'name' | 'updated_at' = 'updated_at';
	let sortDirection: 'asc' | 'desc' = 'desc';
	const sortOrderId = `sort-order-${uuidv4()}`;

	const setSortKey = (key: typeof sortKey) => {
		if (sortKey === key) sortDirection = sortDirection === 'asc' ? 'desc' : 'asc';
		else {
			sortKey = key;
			sortDirection = key === 'updated_at' ? 'desc' : 'asc';
		}
		page = 1;
		announce(sortDirection === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending'));
	};

	// As the note list does: a canvas opens in its own tab beside the list, or here when there are no tabs.
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');
	const open = (href: string) =>
		appLayout?.openPageTab ? appLayout.openPageTab({ href, label: '' }) : goto(href);

	const load = async () => {
		const res = await searchCanvases(getAccessToken(), {
			query,
			page,
			view_option: filters.viewOption,
			permission: filters.permission,
			owner_ids: filters.owners,
			folder_id: folderId,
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
			owners = await getCanvasOwners(getAccessToken()).catch(() => owners);
		}
	};

	$: if ($active && page && filters && folderOption !== undefined && sortKey && sortDirection)
		load();

	const onSearch = () => {
		clearTimeout(searchTimer);
		searchTimer = setTimeout(() => (page === 1 ? load() : (page = 1)), 300);
	};

	const create = async () => {
		const canvas = await createCanvas(getAccessToken(), $i18n.t('Untitled canvas')).catch(
			(error) => {
				toast.error(`${error}`);
				return null;
			}
		);
		if (canvas) open(`/canvases/${canvas.id}`);
	};

	const remove = async (canvas: Canvas) => {
		const ok = await deleteCanvasById(getAccessToken(), canvas.id).catch((error) => {
			toast.error(`${error}`);
			return false;
		});
		if (!ok) return;
		void refreshPins(getAccessToken());
		await load();
	};

	// The open row's menu; a choice in its Move submenu closes it.
	const menus: Record<string, Dropdown> = {};
	const move = async (canvas: Canvas, folderId: string | null) => {
		menus[canvas.id]?.close();
		const moved = await updateCanvasFolderId(getAccessToken(), canvas.id, folderId).catch(
			(error) => {
				toast.error(`${error}`);
				return null;
			}
		);
		if (!moved) return;
		toast.success($i18n.t('Canvas moved successfully'));
		await load();
		for (const id of [canvas.folder_id, folderId]) if (id) void refreshFolderChatLists(id);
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

{#snippet itemMenu(canvas: Canvas)}
	<button type="button" on:click={() => togglePin(getAccessToken(), 'canvas', canvas.id)}>
		{#if isPinned($pins, 'canvas', canvas.id)}
			<PinSlash className="size-3.5" />
			<span class="flex-1 text-start">{$i18n.t('Unpin')}</span>
		{:else}
			<Pin className="size-3.5" />
			<span class="flex-1 text-start">{$i18n.t('Pin to Sidebar')}</span>
		{/if}
	</button>
	{#if canvas.user_id === $user?.id}
		<MoveToFolder folderId={canvas.folder_id} onMove={(id) => move(canvas, id)} />
	{/if}
	{#if canvas.user_id === $user?.id || $user?.role === 'admin'}
		<hr class="border-base-50/30 dark:border-base-800/30" />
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
	{/if}
{/snippet}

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
			<Icon name="search" class="size-3.5 shrink-0" />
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
			<Dropdown align="end">
				<button
					type="button"
					class={iconButton}
					aria-label={$i18n.t('Display options')}
					title={$i18n.t('Display options')}
				>
					<AdjustmentsHorizontal className="size-3.75" />
				</button>
				<DropdownMenu slot="content" className="w-48">
					<div class={menuLabel}>{$i18n.t('Layout')}</div>
					{#each [[null, $i18n.t('List'), 'list'], ['grid', $i18n.t('Grid'), 'grid']] as const as [value, label, icon]}
						<button
							type="button"
							role="menuitemradio"
							aria-checked={displayOption === value}
							on:click={() => setDisplayOption(value)}
						>
							<Icon name={icon} class="size-3.5" />
							<span class="flex-1 text-start">{label}</span>
							{#if displayOption === value}<Check className="size-3! shrink-0" />{/if}
						</button>
					{/each}
				</DropdownMenu>
			</Dropdown>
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
					<span id={sortOrderId} hidden
						>{sortDirection === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending')}</span
					>
					<button
						class="flex min-w-0 items-center gap-1 py-0.5 text-start"
						type="button"
						on:click={() => setSortKey('name')}
						aria-describedby={sortKey === 'name' ? sortOrderId : undefined}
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
			</div>

			{#each groupNotes(canvases) as [timeRange, group], idx (timeRange)}
				<div class="w-full px-2 pb-1 text-xs text-base-500 dark:text-base-500">
					{$i18n.t(timeRange)}
				</div>
				{#if displayOption === 'grid'}
					<!-- The note grid's tiles, with the canvas mark where a note shows its text. -->
					<div
						class="{idx < groupNotes(canvases).length - 1
							? 'mb-3'
							: ''} grid grid-cols-[repeat(auto-fill,minmax(min(104px,100%),1fr))] gap-1.5 p-2"
					>
						{#each group as canvas (canvas.id)}
							<div class="group relative min-w-0 self-start">
								<a
									href={`/canvases/${canvas.id}`}
									on:click={(event) => {
										if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
										event.preventDefault();
										open(`/canvases/${canvas.id}`);
									}}
									class="focus-ring flex min-w-0 flex-col items-center gap-1 rounded-xl px-1 pt-2 pb-1.5 text-center transition-colors duration-75 hover:bg-base-50/60 dark:hover:bg-base-0/4"
									aria-label={canvas.title}
								>
									<span
										class="flex h-[5.75rem] w-[4.75rem] shrink-0 items-center justify-center rounded-lg border border-base-200 bg-base-0 text-base-400 shadow-xs dark:border-base-700 dark:bg-base-850 dark:text-base-500"
										aria-hidden="true"
									>
										{#if canvas.data?.preview && previewBox(canvas.data.preview)}
											<svg
												class="size-full p-1.5"
												viewBox={previewBox(canvas.data.preview) ?? undefined}
												preserveAspectRatio="xMidYMid meet"
												fill="none"
												stroke="currentColor"
											>
												{#each canvas.data.preview.boxes as box}
													<rect
														x={box.x}
														y={box.y}
														width={box.width}
														height={box.height}
														rx={box.shape === 'ellipse' || box.shape === 'pill'
															? Math.min(box.width, box.height) / 2
															: Math.min(box.width, box.height) / 6}
														vector-effect="non-scaling-stroke"
														stroke-dasharray={box.shape === 'group' ? '2 2' : undefined}
														style={colorValue(box.color)
															? `stroke: ${colorValue(box.color)}; fill: ${colorValue(box.color)}26;`
															: ''}
													/>
												{/each}
												{#each canvas.data.preview.lines as line}
													<polyline
														points={line.points
															.map((point: [number, number]) => point.join(','))
															.join(' ')}
														vector-effect="non-scaling-stroke"
														style={colorValue(line.color)
															? `stroke: ${colorValue(line.color)};`
															: ''}
													/>
												{/each}
											</svg>
										{:else}
											<CanvasIcon className="size-5" strokeWidth="1.2" />
										{/if}
									</span>
									<Tooltip content={canvas.title} className="w-full min-w-0" placement="top">
										<span
											dir="auto"
											class="block w-full min-w-0 truncate text-[0.8125rem] leading-[18px] text-base-800 dark:text-base-200"
											>{canvas.title}</span
										>
									</Tooltip>
									<span
										class="block w-full min-w-0 truncate text-xs leading-4 text-base-500 dark:text-base-400"
									>
										{dayjs(canvas.updated_at / 1000000)
											.locale($i18n.language)
											.fromNow()}
									</span>
								</a>
								<Dropdown bind:this={menus[canvas.id]} align="end" closeOnSelect>
									<button
										class="absolute top-2.5 left-[calc(50%_+_12px)] flex size-6 items-center justify-center rounded-md bg-base-0/90 text-base-500 opacity-0 shadow-xs backdrop-blur-sm transition hover:text-base-800 group-hover:opacity-100 group-focus-within:opacity-100 aria-expanded:opacity-100 max-md:opacity-100 dark:bg-base-800/90 dark:text-base-400 dark:hover:text-base-100"
										type="button"
										aria-label={$i18n.t('More')}
									>
										<Icon name="three-dots" class="size-3" strokeWidth={1.4} />
									</button>
									<DropdownMenu slot="content" className="w-40">
										{@render itemMenu(canvas)}
									</DropdownMenu>
								</Dropdown>
							</div>
						{/each}
					</div>
				{:else}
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
											on:click|preventDefault={() => open(`/canvases/${canvas.id}`)}
											>{canvas.title}</a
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
										<div class="row-menu absolute inset-y-0 end-0 flex items-center">
											<Dropdown bind:this={menus[canvas.id]} align="end" closeOnSelect>
												<button
													class="flex size-5 shrink-0 items-center justify-center rounded-lg text-base-400 transition hover:text-base-700 dark:text-base-500 dark:hover:text-base-200"
													type="button"
													aria-label={$i18n.t('More')}
												>
													<EllipsisHorizontal className="size-3.5" />
												</button>
												<DropdownMenu slot="content" className="w-40">
													{@render itemMenu(canvas)}
												</DropdownMenu>
											</Dropdown>
										</div>
									</div>
								</div>
							</li>
						{/each}
					</ul>
				{/if}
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
