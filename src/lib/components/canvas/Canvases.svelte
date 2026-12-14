<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy } from 'svelte';
	import { toast } from 'svelte-sonner';
	import dayjs from '$lib/dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';

	import { WEBUI_NAME, mobile, showSidebar, user } from '$lib/stores';
	import { getPageContext } from '$lib/utils/page';
	import { createCanvas, deleteCanvasById, searchCanvases, type Canvas } from '$lib/apis/canvases';

	import PageTitle from '$lib/components/common/PageTitle.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Pagination from '$lib/components/common/Pagination.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import ChatParticipants from '$lib/components/common/ChatParticipants.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import SidebarIcon from '$lib/components/icons/Sidebar.svelte';

	dayjs.extend(relativeTime);

	const i18n: typeof i18nType = getContext('i18n');
	const { goto, active, tab: pageTab } = getPageContext();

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

	const load = async () => {
		const res = await searchCanvases(localStorage.token, query, page).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (res) {
			canvases = res.items;
			total = res.total;
		}
	};

	$: if ($active && page) load();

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
		if (canvas) goto(`/canvases/${canvas.id}`);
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

<div class="h-full overflow-y-auto px-2.5 pb-1">
	<div class="space-y-1">
		<div class="flex h-8 items-center gap-1">
			{#if $mobile && !pageTab}
				<div class="{$showSidebar ? 'md:hidden' : ''} flex flex-none items-center">
					<Tooltip content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}>
						<button
							class="flex size-7 items-center justify-center text-base-400 transition"
							aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
							on:click={() => showSidebar.set(!$showSidebar)}
							type="button"
						>
							<SidebarIcon className="size-4" />
						</button>
					</Tooltip>
				</div>
			{/if}

			<label
				class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
			>
				<Icon name="search" size={14} class="shrink-0" />
				<input
					bind:this={searchInput}
					class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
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

		{#if canvases === null}
			<div class="flex min-h-[calc(100dvh-13rem)] w-full items-center justify-center">
				<Spinner className="size-5" />
			</div>
		{:else if canvases.length === 0}
			<div class="flex min-h-[calc(100dvh-13rem)] w-full flex-col items-center justify-center">
				<div class="max-w-sm text-center text-base-900 dark:text-base-100">
					<div class="mb-1.5 text-sm">
						{query ? $i18n.t('No results found') : $i18n.t('No canvases yet')}
					</div>
					<div class="text-center text-xs leading-5 text-base-500">
						{query
							? $i18n.t('Try adjusting your search or filter to find what you are looking for.')
							: $i18n.t(
									'Draw boxes, arrows and sketches with your team and your models, on one shared whiteboard.'
								)}
					</div>
				</div>
			</div>
		{:else}
			<div class="gap-y-0.5 grid my-1">
				{#each canvases as canvas (canvas.id)}
					<div
						role="presentation"
						class="group flex min-h-8 w-full cursor-pointer items-center gap-2 overflow-hidden rounded-xl px-2 py-1 text-start"
						on:click={(e) => {
							if (e.target instanceof Element && e.target.closest('a, button')) return;
							goto(`/canvases/${canvas.id}`);
						}}
					>
						<div class="flex min-w-0 flex-1 items-center overflow-hidden">
							<a
								href={`/canvases/${canvas.id}`}
								class="focus-ring block truncate rounded text-[0.8125rem] leading-5 text-base-800 group-hover:underline focus-visible:underline dark:text-base-200"
								on:click|preventDefault={() => goto(`/canvases/${canvas.id}`)}>{canvas.title}</a
							>
						</div>

						<div class="flex w-28 shrink-0 items-center justify-end gap-2 self-center">
							<div class="hidden shrink-0 md:flex">
								<ChatParticipants owner={{ id: canvas.user_id, name: canvas.user?.name ?? null }} />
							</div>
							<Tooltip
								content={dayjs(canvas.updated_at / 1000000)
									.locale($i18n.language)
									.format('LLLL')}
								className="min-w-0"
							>
								<div class="truncate text-[0.6875rem] leading-5 text-base-500">
									{dayjs(canvas.updated_at / 1000000)
										.locale($i18n.language)
										.fromNow()}
								</div>
							</Tooltip>
						</div>

						{#if canvas.user_id === $user?.id || $user?.role === 'admin'}
							<Dropdown align="end" closeOnSelect>
								<button
									class="flex size-6 items-center justify-center rounded-lg text-base-400 transition dark:text-base-500"
									type="button"
									aria-label={$i18n.t('More')}
								>
									<EllipsisHorizontal className="size-4" />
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
						{:else}
							<div class="size-6"></div>
						{/if}
					</div>
				{/each}
			</div>

			{#if total > PER_PAGE}
				<div class="flex justify-center mt-4 mb-2">
					<Pagination bind:page count={total} perPage={PER_PAGE} />
				</div>
			{/if}
		{/if}
	</div>
</div>
