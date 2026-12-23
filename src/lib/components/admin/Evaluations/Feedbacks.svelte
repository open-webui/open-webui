<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { withListFocus } from '$lib/utils/listFocus';
	import { toast } from 'svelte-sonner';
	import fileSaver from 'file-saver';
	const { saveAs } = fileSaver;

	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	dayjs.extend(relativeTime);

	import { onMount, getContext } from 'svelte';
	let listElement: HTMLElement;
	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	import {
		deleteFeedbackById,
		exportAllFeedbacks,
		getFeedbackItems,
		getFeedbackModelIds
	} from '$lib/apis/evaluations';

	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Download from '$lib/components/icons/Download.svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import CloudArrowUp from '$lib/components/icons/CloudArrowUp.svelte';
	import Pagination from '$lib/components/common/Pagination.svelte';
	import FeedbackMenu from './FeedbackMenu.svelte';
	import FeedbackModal from './FeedbackModal.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';

	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';
	import { adminFeedbackCount, config } from '$lib/stores';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import FilterMenu from '$lib/components/workspace/common/FilterMenu.svelte';
	import FileNavIcon from '$lib/components/chat/FileNav/Icon.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	let page = 1;
	let items = null;
	let total = null;

	let orderBy: string = 'updated_at';
	let direction: 'asc' | 'desc' = 'desc';

	let selectedModelId: string = '';
	let query = '';
	let searchInput: HTMLInputElement;
	let debounceTimer: ReturnType<typeof setTimeout>;
	let modelIds: string[] = [];

	const setSortKey = (key) => {
		if (orderBy === key) {
			direction = direction === 'asc' ? 'desc' : 'asc';
		} else {
			orderBy = key;
			direction = key === 'updated_at' ? 'desc' : 'asc';
		}
		page = 1;
	};

	let showFeedbackModal = false;
	let selectedFeedback = null;
	let showDeleteConfirm = false;
	let deleteFeedbackId = '';

	const openFeedbackModal = (feedback) => {
		showFeedbackModal = true;
		selectedFeedback = feedback;
	};

	const closeFeedbackModal = () => {
		showFeedbackModal = false;
		selectedFeedback = null;
	};

	// CRUD operations

	const getFeedbacks = async () => {
		try {
			const res = await getFeedbackItems(
				getAccessToken(),
				orderBy,
				direction,
				page,
				selectedModelId,
				query
			).catch((error) => {
				toast.error(`${error}`);
				return null;
			});

			if (res) {
				items = res.items;
				total = res.total;
				adminFeedbackCount.set(total);
			}
		} catch (err) {
			console.error(err);
		}
	};

	$: if (orderBy && direction && page !== undefined) {
		getFeedbacks();
	}

	// Searches the server once typing pauses, from the first page.
	const searchHandler = () => {
		clearTimeout(debounceTimer);
		debounceTimer = setTimeout(() => {
			if (page === 1) {
				getFeedbacks();
			} else {
				page = 1;
			}
		}, 500);
	};

	const loadModelIds = async () => {
		try {
			const res = await getFeedbackModelIds(getAccessToken());
			if (res) {
				modelIds = res;
			}
		} catch (err) {
			console.error(err);
		}
	};

	const deleteFeedbackHandler = async (feedbackId: string) => {
		const response = await deleteFeedbackById(getAccessToken(), feedbackId).catch((err) => {
			toast.error(err);
			return null;
		});
		if (response) {
			toast.success($i18n.t('Feedback deleted successfully'));
			await loadModelIds();
			if (!modelIds.includes(selectedModelId)) {
				selectedModelId = '';
			}
			page = 1;
			await getFeedbacks();
		}
	};

	const shareHandler = async () => {
		// LICENSE covers this Open WebUI Community wordmark.
		// Do not alter, remove, obscure, or replace it except as LICENSE permits:
		// https://docs.openwebui.com/license.
		toast.success($i18n.t('Redirecting you to Open WebUI Community'));

		// remove snapshot from feedbacks
		const feedbacksToShare = feedbacks.map((f) => {
			const { snapshot, user, ...rest } = f;
			return rest;
		});
		console.log(feedbacksToShare);

		const url = 'https://openwebui.com';
		const tab = await window.open(`${url}/leaderboard`, '_blank');

		// Define the event handler function
		const messageHandler = (event) => {
			if (event.origin !== url) return;
			if (event.data === 'loaded') {
				tab.postMessage(JSON.stringify(feedbacksToShare), '*');

				// Remove the event listener after handling the message
				window.removeEventListener('message', messageHandler);
			}
		};

		window.addEventListener('message', messageHandler, false);
	};

	const feedbacksToCsv = (feedbacks) => {
		const rows = feedbacks.map((f) => {
			const { data, ...rest } = f;
			return {
				id: rest.id,
				user_id: rest.user_id,
				chat_id: rest.meta?.chat_id ?? '',
				model_id: data?.model_id ?? '',
				sibling_model_ids: (data?.sibling_model_ids ?? []).join(';'),
				rating: data?.rating ?? '',
				reason: data?.reason ?? '',
				comment: data?.comment ?? '',
				created_at: rest.created_at,
				updated_at: rest.updated_at
			};
		});

		if (rows.length === 0) return '';

		const headers = Object.keys(rows[0]);
		const escape = (val) => {
			const s = String(val ?? '');
			return s.includes(',') || s.includes('"') || s.includes('\n')
				? `"${s.replace(/"/g, '""')}"`
				: s;
		};

		return [headers.join(','), ...rows.map((r) => headers.map((h) => escape(r[h])).join(','))].join(
			'\n'
		);
	};

	const exportHandler = async (format: 'json' | 'csv' = 'json') => {
		const _feedbacks = await exportAllFeedbacks(getAccessToken(), selectedModelId).catch((err) => {
			toast.error(err);
			return null;
		});

		if (_feedbacks) {
			if (format === 'csv') {
				const csv = feedbacksToCsv(_feedbacks);
				let blob = new Blob([csv], { type: 'text/csv' });
				saveAs(blob, `feedback-history-export-${Date.now()}.csv`);
			} else {
				let blob = new Blob([JSON.stringify(_feedbacks)], {
					type: 'application/json'
				});
				saveAs(blob, `feedback-history-export-${Date.now()}.json`);
			}
		}
	};

	onMount(() => {
		loadModelIds();
	});
</script>

<FeedbackModal bind:show={showFeedbackModal} {selectedFeedback} onClose={closeFeedbackModal} />

<ConfirmDialog
	bind:show={showDeleteConfirm}
	confirmLabel={$i18n.t('Delete')}
	on:confirm={() => withListFocus(listElement, deleteFeedbackId, deleteFeedbackHandler)}
/>

<h2 class="mb-1 text-sm font-normal text-base-900 dark:text-base-0">
	<slot name="title" />
</h2>

<div bind:this={listElement}>
	<div class="sticky top-0 z-10 pb-1 bg-base-0 dark:bg-base-900">
		<div class="flex h-8 items-center gap-1">
			<div class="sr-only" aria-live="polite" aria-atomic="true">
				{#if query && items !== null}
					{(total ?? items.length === 0)
						? $i18n.t('No feedback found')
						: (total ?? items.length === 1)
							? $i18n.t('1 item')
							: $i18n.t('{{count}} items', { count: total ?? items.length })}
				{/if}
			</div>
			<label
				class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
			>
				<FileNavIcon name="search" class="size-3.5 shrink-0" />
				<input
					bind:this={searchInput}
					class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
					bind:value={query}
					on:input={searchHandler}
					aria-label={$i18n.t('Search')}
					placeholder={$i18n.t('Search')}
				/>
				{#if query}
					<button
						type="button"
						class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
						aria-label={$i18n.t('Clear search')}
						on:click={() => {
							query = '';
							searchHandler();
							searchInput?.focus();
						}}
					>
						<XMark className="size-3" strokeWidth="2" />
					</button>
				{/if}
			</label>
			<div class="flex shrink-0 items-center gap-1">
				<FilterMenu
					sections={[
						...(modelIds.length > 0
							? [
									{
										label: $i18n.t('Model'),
										value: selectedModelId,
										items: modelIds.map((mid) => ({ value: mid, label: mid })),
										onChange: (value: string) => {
											selectedModelId = value;
											page = 1;
											getFeedbacks();
										}
									}
								]
							: []),
						{
							label: $i18n.t('Sort'),
							value: orderBy === 'updated_at' ? '' : orderBy,
							items: [
								{ value: 'rating', label: $i18n.t('Result') },
								{ value: 'model_id', label: $i18n.t('Model') },
								{ value: 'username', label: $i18n.t('User') }
							],
							onChange: (value: string) => {
								orderBy = value || 'updated_at';
								direction = orderBy === 'updated_at' ? 'desc' : 'asc';
								page = 1;
							}
						}
					]}
				/>

				{#if total > 0}
					<Dropdown closeOnSelect align="end">
						<button
							class="relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0"
							type="button"
							aria-label={$i18n.t('Actions')}
							title={$i18n.t('Actions')}
						>
							<EllipsisHorizontal className="size-3.5" />
						</button>

						<div slot="content">
							<DropdownMenu className="min-w-[10.625rem] shadow-sm">
								<button
									class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
									type="button"
									on:click={() => exportHandler('json')}
								>
									<Download className="size-3.5" />
									{$i18n.t('Export as JSON')}
								</button>

								<button
									class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
									type="button"
									on:click={() => exportHandler('csv')}
								>
									<Download className="size-3.5" />
									{$i18n.t('Export as CSV')}
								</button>
							</DropdownMenu>
						</div>
					</Dropdown>
				{/if}
			</div>
		</div>
	</div>

	{#if items === null || total === null}
		<div class="flex min-h-20 items-center justify-center">
			<Spinner className="size-5" />
		</div>
	{:else}
		<div class="scrollbar-hidden relative whitespace-nowrap overflow-x-auto max-w-full">
			{#if (items ?? []).length === 0}
				<div
					class="flex min-h-20 items-center justify-center px-4 text-center text-xs text-base-500 dark:text-base-400"
				>
					<div tabindex="-1" data-focus-fallback>
						{$i18n.t('No feedback found')}
					</div>
				</div>
			{:else}
				<table
					class="w-full text-xs text-start text-base-500 dark:text-base-400 table-auto max-w-full"
				>
					<thead class="text-xs text-base-500 dark:text-base-400">
						<tr>
							<th
								scope="col"
								class="font-normal select-none w-3"
								aria-sort={orderBy === 'username'
									? direction === 'asc'
										? 'ascending'
										: 'descending'
									: 'none'}
							>
								<button
									type="button"
									class="flex w-full cursor-pointer gap-1 items-center justify-end px-1.5 py-0.5"
									on:click={() => setSortKey('username')}
								>
									{$i18n.t('User')}
									{#if orderBy === 'username'}
										<span class="font-normal">
											{#if direction === 'asc'}
												<ChevronUp className="size-2" />
											{:else}
												<ChevronDown className="size-2" />
											{/if}
										</span>
									{:else}
										<span class="invisible">
											<ChevronUp className="size-2" />
										</span>
									{/if}
								</button>
							</th>

							<th
								scope="col"
								class="font-normal select-none"
								aria-sort={orderBy === 'model_id'
									? direction === 'asc'
										? 'ascending'
										: 'descending'
									: 'none'}
							>
								<button
									type="button"
									class="flex w-full cursor-pointer gap-1 items-center px-1.5 py-0.5"
									on:click={() => setSortKey('model_id')}
								>
									{$i18n.t('Models')}
									{#if orderBy === 'model_id'}
										<span class="font-normal">
											{#if direction === 'asc'}
												<ChevronUp className="size-2" />
											{:else}
												<ChevronDown className="size-2" />
											{/if}
										</span>
									{:else}
										<span class="invisible">
											<ChevronUp className="size-2" />
										</span>
									{/if}
								</button>
							</th>

							<th
								scope="col"
								class="font-normal text-end select-none w-fit"
								aria-sort={orderBy === 'rating'
									? direction === 'asc'
										? 'ascending'
										: 'descending'
									: 'none'}
							>
								<button
									type="button"
									class="flex w-full cursor-pointer gap-1 items-center justify-end px-1.5 py-0.5"
									on:click={() => setSortKey('rating')}
								>
									{$i18n.t('Result')}
									{#if orderBy === 'rating'}
										<span class="font-normal">
											{#if direction === 'asc'}
												<ChevronUp className="size-2" />
											{:else}
												<ChevronDown className="size-2" />
											{/if}
										</span>
									{:else}
										<span class="invisible">
											<ChevronUp className="size-2" />
										</span>
									{/if}
								</button>
							</th>

							<th
								scope="col"
								class="font-normal text-end select-none w-0"
								aria-sort={orderBy === 'updated_at'
									? direction === 'asc'
										? 'ascending'
										: 'descending'
									: 'none'}
							>
								<button
									type="button"
									class="flex w-full cursor-pointer gap-1 items-center justify-end px-1.5 py-0.5"
									on:click={() => setSortKey('updated_at')}
								>
									{$i18n.t('Updated At')}
									{#if orderBy === 'updated_at'}
										<span class="font-normal">
											{#if direction === 'asc'}
												<ChevronUp className="size-2" />
											{:else}
												<ChevronDown className="size-2" />
											{/if}
										</span>
									{:else}
										<span class="invisible">
											<ChevronUp className="size-2" />
										</span>
									{/if}
								</button>
							</th>

							<th scope="col" class="font-normal select-none w-0">
								<span class="sr-only">{$i18n.t('Actions')}</span>
							</th>
						</tr>
					</thead>
					<tbody class="">
						{#each items as feedback (feedback.id)}
							<tr
								class="cursor-pointer [&>*]:transition-colors hover:[&>*]:bg-base-1000/[0.035] dark:hover:[&>*]:bg-base-0/[0.045] [&>*:first-child]:rounded-s-lg [&>*:last-child]:rounded-e-lg"
								on:click={() => openFeedbackModal(feedback)}
							>
								<td class="px-1.5 py-1">
									<div class="flex justify-center">
										<Tooltip content={feedback?.user?.name}>
											<div class="shrink-0">
												<img
													src={`${WEBUI_API_BASE_URL}/users/${feedback.user.id}/profile/image`}
													alt={feedback?.user?.name}
													class="size-5 rounded-full object-cover shrink-0"
												/>
											</div>
										</Tooltip>
									</div>
								</td>

								<th scope="row" class="px-1.5 py-1 w-full max-w-0 font-normal text-start">
									<div class="flex flex-col items-start gap-0.5 h-full">
										<div class="flex flex-col h-full max-w-full">
											{#if feedback.data?.sibling_model_ids}
												<Tooltip
													content={feedback.data?.model_id}
													placement="top-start"
													className="flex min-w-0"
												>
													<button
														type="button"
														class="cursor-pointer text-start text-base-800 dark:text-base-200 flex-1 truncate"
														on:click={() => openFeedbackModal(feedback)}
													>
														{feedback.data?.model_id}
													</button>
												</Tooltip>

												<Tooltip
													content={feedback.data.sibling_model_ids.join(', ')}
													className="flex min-w-0"
												>
													<div class="text-[0.6875rem] text-base-500 dark:text-base-400 truncate">
														{#if feedback.data.sibling_model_ids.length > 2}
															<!-- {$i18n.t('and {{COUNT}} more')} -->
															{feedback.data.sibling_model_ids.slice(0, 2).join(', ')}, {$i18n.t(
																'and {{COUNT}} more',
																{ COUNT: feedback.data.sibling_model_ids.length - 2 }
															)}
														{:else}
															{feedback.data.sibling_model_ids.join(', ')}
														{/if}
													</div>
												</Tooltip>
											{:else}
												<Tooltip
													content={feedback.data?.model_id}
													placement="top-start"
													className="flex min-w-0"
												>
													<button
														type="button"
														class="cursor-pointer text-start text-base-800 dark:text-base-200 flex-1 truncate"
														on:click={() => openFeedbackModal(feedback)}
													>
														{feedback.data?.model_id}
													</button>
												</Tooltip>
											{/if}
										</div>
									</div>
								</th>

								{#if feedback?.data?.rating}
									<td class="px-1.5 py-1 text-end w-max">
										<div class=" flex justify-end">
											{#if feedback?.data?.rating.toString() === '1'}
												<Badge type="info" content={$i18n.t('Won')} />
											{:else if feedback?.data?.rating.toString() === '0'}
												<Badge type="muted" content={$i18n.t('Draw')} />
											{:else if feedback?.data?.rating.toString() === '-1'}
												<Badge type="error" content={$i18n.t('Lost')} />
											{/if}
										</div>
									</td>
								{/if}

								<td class="px-1.5 py-1 text-end">
									{dayjs(feedback.updated_at * 1000)
										.locale($i18n.language)
										.fromNow()}
								</td>

								<td class="px-1.5 py-1 text-end" on:click={(e) => e.stopPropagation()}>
									<FeedbackMenu
										on:delete={() => {
											deleteFeedbackId = feedback.id;
											showDeleteConfirm = true;
										}}
									>
										<button
											class="flex rounded-lg p-1 text-base-400 transition-colors hover:text-base-700 dark:text-base-600 dark:hover:text-base-300"
											data-focus-row={feedback.id}
											aria-label={$i18n.t('More')}
										>
											<EllipsisHorizontal className="size-3.5" />
										</button>
									</FeedbackMenu>
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			{/if}
		</div>

		{#if total > 30}
			<Pagination bind:page count={total} perPage={30} />
		{/if}
	{/if}
</div>
