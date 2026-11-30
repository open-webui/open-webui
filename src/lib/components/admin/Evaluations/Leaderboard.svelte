<script lang="ts">
	import { getContext } from 'svelte';
	import { adminLeaderboardCount, models } from '$lib/stores';
	import { getLeaderboard } from '$lib/apis/evaluations';
	import ModelModal from './LeaderboardModal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import { WEBUI_API_BASE_URL } from '$lib/constants';

	const i18n: any = getContext('i18n');

	let rankedModels = [];
	let query = '';
	let loading = true;
	let debounceTimer: ReturnType<typeof setTimeout>;
	let orderBy = 'rating';
	let direction: 'asc' | 'desc' = 'desc';

	let showModal = false;
	let selectedModel = null;

	const toggleSort = (key: string) => {
		if (orderBy === key) {
			direction = direction === 'asc' ? 'desc' : 'asc';
		} else {
			orderBy = key;
			direction = key === 'name' ? 'asc' : 'desc';
		}
	};

	const openModal = (model) => {
		selectedModel = model;
		showModal = true;
	};

	const closeModal = () => {
		selectedModel = null;
		showModal = false;
	};

	const loadLeaderboard = async (searchQuery = '') => {
		loading = true;
		try {
			const result = await getLeaderboard(localStorage.token, searchQuery);
			const statsMap = new Map((result?.entries ?? []).map((e) => [e.model_id, e]));
			const modelMap = new Map(($models ?? []).map((m) => [m.id, m]));

			const activeModels = ($models ?? [])
				.filter((m) => m?.owned_by !== 'router' && !m?.info?.meta?.hidden)
				.map((model) => {
					const s = statsMap.get(model.id);
					return {
						...model,
						rating: s?.rating ?? '-',
						stats: {
							count: s ? s.won + s.lost : 0,
							won: s?.won?.toString() ?? '-',
							lost: s?.lost?.toString() ?? '-'
						},
						top_tags: s?.top_tags ?? []
					};
				});

			const evaluatedModels = (result?.entries ?? [])
				.filter((entry) => !modelMap.has(entry.model_id))
				.map((entry) => ({
					id: entry.model_id,
					name: entry.model_id,
					rating: entry.rating,
					stats: {
						count: entry.won + entry.lost,
						won: entry.won.toString(),
						lost: entry.lost.toString()
					},
					top_tags: entry.top_tags ?? []
				}));

			rankedModels = [...activeModels, ...evaluatedModels].sort((a, b) => {
				if (a.rating === '-') return 1;
				if (b.rating === '-') return -1;
				return b.rating - a.rating;
			});
			adminLeaderboardCount.set(rankedModels.length);
		} catch (err) {
			console.error('Leaderboard load failed:', err);
		}
		loading = false;
	};

	const debouncedLoad = () => {
		loading = true;
		clearTimeout(debounceTimer);
		debounceTimer = setTimeout(() => loadLeaderboard(query), 500);
	};

	$: if (query !== null) {
		debouncedLoad();
	}

	$: sortedModels = [...rankedModels].sort((a, b) => {
		const getValue = (m, key) => {
			if (key === 'name') return m.name ?? m.id ?? '';
			if (key === 'rating') return m.rating === '-' ? -Infinity : m.rating;
			if (key === 'won' || key === 'lost') {
				const v = m.stats[key];
				return v === '-' ? -Infinity : Number(v);
			}
			return 0;
		};
		const aVal = getValue(a, orderBy);
		const bVal = getValue(b, orderBy);
		if (orderBy === 'name') {
			return direction === 'asc' ? aVal.localeCompare(bVal) : bVal.localeCompare(aVal);
		}
		return direction === 'asc' ? aVal - bVal : bVal - aVal;
	});
</script>

<ModelModal bind:show={showModal} model={selectedModel} onClose={closeModal} />

<div>
	<div class="sticky top-0 z-10 bg-base-0 dark:bg-base-900">
		<div class="flex h-8 flex-1 items-center w-full gap-2">
			<div class="flex min-w-0 flex-1 items-center">
				<div class="self-center ml-1 mr-3">
					<Search className="size-3.5" />
				</div>
				<input
					class="w-full text-sm pr-4 py-1 rounded-r-xl outline-hidden bg-transparent"
					bind:value={query}
					aria-label={$i18n.t('Search')}
					placeholder={$i18n.t('Search')}
				/>

				{#if query}
					<div class="self-center pl-1.5 translate-y-[0.5px] rounded-l-xl bg-transparent">
						<button
							class="py-0.5 rounded-full transition hover:text-base-900 dark:hover:text-base-100 text-base-500 dark:text-base-400 px-0"
							aria-label={$i18n.t('Clear search')}
							on:click={() => {
								query = '';
							}}
						>
							<XMark className="size-3" strokeWidth="2" />
						</button>
					</div>
				{/if}
			</div>
		</div>
	</div>

	<div
		class="scrollbar-hidden relative whitespace-nowrap overflow-x-auto max-w-full rounded-sm min-h-[6.25rem]"
	>
		{#if loading}
			<div
				class="absolute inset-0 flex items-center justify-center z-10 bg-base-0/50 dark:bg-base-900/50"
			>
				<Spinner className="size-5" />
			</div>
		{/if}

		{#if !rankedModels.length && !loading}
			<div class="text-center text-xs text-base-500 py-1">{$i18n.t('No models found')}</div>
		{:else if rankedModels.length}
			<table
				class="w-full text-sm text-left text-base-500 dark:text-base-400 {loading
					? 'opacity-20'
					: ''}"
			>
				<thead class="text-xs text-base-800 uppercase bg-transparent dark:text-base-200">
					<tr class="border-b-[1.5px] border-base-50 dark:border-base-850/30">
						{#each [{ key: 'rating', label: 'RK', class: 'w-3' }, { key: 'name', label: $i18n.t('Model'), class: '' }, { key: 'rating', label: $i18n.t('Rating'), class: 'text-right w-fit' }, { key: 'won', label: $i18n.t('Won'), class: 'text-right w-5' }, { key: 'lost', label: $i18n.t('Lost'), class: 'text-right w-5' }] as col}
							<th
								scope="col"
								class="font-normal select-none {col.class}"
								aria-sort={orderBy === col.key
									? direction === 'asc'
										? 'ascending'
										: 'descending'
									: 'none'}
							>
								<button
									type="button"
									class="flex w-full cursor-pointer gap-1.5 items-center px-2.5 py-2 uppercase {col.class.includes(
										'right'
									)
										? 'justify-end'
										: ''}"
									on:click={() => toggleSort(col.key)}
								>
									{$i18n.t(col.label)}
									{#if orderBy === col.key}
										{#if direction === 'asc'}<ChevronUp className="size-2" />{:else}<ChevronDown
												className="size-2"
											/>{/if}
									{:else}
										<span class="invisible"><ChevronUp className="size-2" /></span>
									{/if}
								</button>
							</th>
						{/each}
					</tr>
				</thead>
				<tbody>
					{#each sortedModels as model, idx (model.id)}
						<tr
							class="text-xs group cursor-pointer hover:bg-base-50 dark:hover:bg-base-850/50 transition"
							on:click={() => openModal(model)}
						>
							<td class="px-3 py-1.5 font-normal text-base-900 dark:text-base-0">
								{model.rating !== '-' ? idx + 1 : '-'}
							</td>
							<td class="px-3 py-1.5 w-full max-w-0">
								<div class="flex items-center gap-2">
									<img
										src="{WEBUI_API_BASE_URL}/models/model/profile/image?id={model.id}&v={model.info
											?.updated_at}"
										alt={model.name}
										loading="lazy"
										class="size-5 rounded-full object-cover shrink-0"
										on:error={(e) => {
											// LICENSE covers this Open WebUI fallback logo.
											// Do not alter, remove, obscure, or replace it except as LICENSE permits:
											// https://docs.openwebui.com/license.
											e.target.src = '/favicon.png';
										}}
									/>
									<Tooltip
										content={`${model.name} (${model.id})`}
										placement="top-start"
										className="flex min-w-0"
									>
										<button
											type="button"
											class="cursor-pointer font-normal text-left text-base-800 dark:text-base-200 truncate"
											on:click={() => openModal(model)}>{model.name}</button
										>
									</Tooltip>
								</div>
							</td>
							<td class="px-3 py-1.5 text-right font-normal text-base-900 dark:text-base-0">
								{model.rating}
							</td>
							<td class="px-3 py-1.5 text-right font-normal text-green-500 w-10">
								{#if model.stats.won === '-'}-{:else}
									<span class="hidden group-hover:inline"
										>{((Number(model.stats.won) / model.stats.count) * 100).toFixed(1)}%</span
									>
									<span class="group-hover:hidden">{model.stats.won}</span>
								{/if}
							</td>
							<td class="px-3 py-1.5 text-right font-normal text-red-500 w-10">
								{#if model.stats.lost === '-'}-{:else}
									<span class="hidden group-hover:inline"
										>{((Number(model.stats.lost) / model.stats.count) * 100).toFixed(1)}%</span
									>
									<span class="group-hover:hidden">{model.stats.lost}</span>
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		{/if}
	</div>
</div>

<div class="text-base-500 text-xs mt-1.5 w-full flex justify-end">
	<div class="text-right">
		<div class="line-clamp-1">
			ⓘ {$i18n.t(
				'The evaluation leaderboard is based on the Elo rating system and is updated in real-time.'
			)}
		</div>
	</div>
</div>
