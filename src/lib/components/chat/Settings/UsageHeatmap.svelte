<script context="module" lang="ts">
	const palettes = [
		[
			'bg-base-100 dark:bg-base-800',
			'bg-green-100 dark:bg-green-900/40',
			'bg-green-300 dark:bg-green-700/60',
			'bg-green-500 dark:bg-green-600/80',
			'bg-green-700 dark:bg-green-500'
		],
		[
			'bg-base-100 dark:bg-base-800',
			'bg-blue-100 dark:bg-blue-900/40',
			'bg-blue-300 dark:bg-blue-700/60',
			'bg-blue-500 dark:bg-blue-600/80',
			'bg-blue-700 dark:bg-blue-500'
		],
		[
			'bg-base-100 dark:bg-base-800',
			'bg-purple-100 dark:bg-purple-900/40',
			'bg-purple-300 dark:bg-purple-700/60',
			'bg-purple-500 dark:bg-purple-600/80',
			'bg-purple-700 dark:bg-purple-500'
		],
		[
			'bg-base-100 dark:bg-base-800',
			'bg-orange-100 dark:bg-orange-900/40',
			'bg-orange-300 dark:bg-orange-700/60',
			'bg-orange-500 dark:bg-orange-600/80',
			'bg-orange-700 dark:bg-orange-500'
		],
		[
			'bg-base-100 dark:bg-base-800',
			'bg-rose-100 dark:bg-rose-900/40',
			'bg-rose-300 dark:bg-rose-700/60',
			'bg-rose-500 dark:bg-rose-600/80',
			'bg-rose-700 dark:bg-rose-500'
		],
		[
			'bg-base-100 dark:bg-base-800',
			'bg-yellow-100 dark:bg-yellow-900/40',
			'bg-yellow-300 dark:bg-yellow-700/60',
			'bg-yellow-500 dark:bg-yellow-600/80',
			'bg-yellow-700 dark:bg-yellow-500'
		],
		[
			'bg-base-100 dark:bg-base-800',
			'bg-cyan-100 dark:bg-cyan-900/40',
			'bg-cyan-300 dark:bg-cyan-700/60',
			'bg-cyan-500 dark:bg-cyan-600/80',
			'bg-cyan-700 dark:bg-cyan-500'
		],
		[
			'bg-base-100 dark:bg-base-800',
			'bg-red-100 dark:bg-red-900/40',
			'bg-red-300 dark:bg-red-700/60',
			'bg-red-500 dark:bg-red-600/80',
			'bg-red-700 dark:bg-red-500'
		],
		[
			'bg-base-100 dark:bg-base-800',
			'bg-base-200 dark:bg-base-850',
			'bg-base-500 dark:bg-base-700',
			'bg-base-700 dark:bg-base-500',
			'bg-base-850 dark:bg-base-200'
		]
	];

	/** The colors of a model's days, from none to most. */
	export const modelPalette = (modelId: string | null) => {
		if (!modelId) {
			return palettes[0];
		}

		const charCode = modelId.toLowerCase().charCodeAt(0);
		const index = Math.max(0, charCode - 97) % palettes.length;
		return palettes[index];
	};
</script>

<script lang="ts">
	import { getContext } from 'svelte';
	import type { Writable } from 'svelte/store';

	import type { UserUsageHeatmapEntry } from '$lib/apis/users';
	import { models } from '$lib/stores';
	import { modelNameFromId } from '$lib/utils/machines';
	import { formatNumber } from '$lib/utils';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	/** One entry per day, oldest first. As many of the latest weeks show as the width has room for. */
	export let days: UserUsageHeatmapEntry[];
	/** Weeks to show even where they get small. */
	export let minColumns = 1;
	export let showMonths = false;
	/** What a cell's tooltip calls its time. */
	export let labelFor: (entry: UserUsageHeatmapEntry) => string = (entry) => entry.date;

	const i18n: Writable<any> = getContext('i18n');

	type HeatmapCell = UserUsageHeatmapEntry | null;
	type MonthLabel = { label: string; column: number; span: number };

	const MIN_CELL_PX = 8;
	const MAX_CELL_PX = 10;
	const GAP_PX = 4;
	const MIN_MONTH_LABEL_GAP = 6;

	let width = 0;

	$: modelNames = new Map(($models ?? []).map((model) => [model.id, model.name || model.id]));
	$: totalColumns = Math.max(Math.ceil(days.length / 7), 1);
	$: visibleColumns = Math.min(
		totalColumns,
		Math.max(minColumns, Math.floor((width + GAP_PX) / (MIN_CELL_PX + GAP_PX)))
	);
	$: cells = buildHeatmapCells(days, visibleColumns);
	$: columns = Math.max(Math.ceil(cells.length / 7), 1);
	$: gridWidth = `${columns * MAX_CELL_PX + (columns - 1) * GAP_PX}px`;
	$: monthLabels = showMonths ? buildMonthLabels(cells, columns) : [];

	const buildHeatmapCells = (data: UserUsageHeatmapEntry[], visibleColumns: number) => {
		if (data.length === 0) {
			return [];
		}

		const cells = data.slice(-Math.max(7, visibleColumns * 7));
		const trailingBlanks = Array.from({ length: (7 - (cells.length % 7)) % 7 }, () => null);
		return [...cells, ...trailingBlanks];
	};

	const buildMonthLabels = (cells: HeatmapCell[], columns: number): MonthLabel[] => {
		const labels: MonthLabel[] = [];
		let currentMonth = '';
		let lastLabelColumn = -MIN_MONTH_LABEL_GAP;

		cells.forEach((entry, index) => {
			if (!entry) {
				return;
			}

			const month = entry.date.slice(0, 7);
			if (month === currentMonth) {
				return;
			}

			const column = Math.floor(index / 7) + 1;
			if (column - lastLabelColumn < MIN_MONTH_LABEL_GAP) {
				currentMonth = month;
				return;
			}

			labels.push({
				label: new Date(`${entry.date}T00:00:00`).toLocaleString($i18n.language, {
					month: 'short'
				}),
				column,
				span: Math.min(MIN_MONTH_LABEL_GAP, columns - column + 1)
			});
			lastLabelColumn = column;
			currentMonth = month;
		});

		return labels;
	};

	const topItem = (entry: UserUsageHeatmapEntry) => {
		const models = Object.entries(entry.models ?? {}).sort((a, b) => b[1] - a[1]);
		return models[0]?.[0] ?? null;
	};

	const intensity = (entry: UserUsageHeatmapEntry) => {
		const count = entry.messages;
		if (count >= 20) return 4;
		if (count >= 10) return 3;
		if (count >= 5) return 2;
		if (count > 0) return 1;
		return 0;
	};

	const modelName = (id: string) => modelNames.get(id) ?? modelNameFromId(id);

	const tooltipFor = (entry: UserUsageHeatmapEntry) => {
		const model = topItem(entry);
		const models = Object.entries(entry.models ?? {}).sort((a, b) => b[1] - a[1]);
		const modelSummary =
			models.length > 0
				? models
						.slice(0, 3)
						.map(([id, count]) => `${modelName(id)} ${count}`)
						.join(', ')
				: $i18n.t('No model data');

		return `${labelFor(entry)}: ${formatNumber(entry.tokens)} ${$i18n.t('tokens')}, ${entry.messages.toLocaleString()} ${$i18n.t('messages')}, ${entry.chats.toLocaleString()} ${$i18n.t('chats')}${model ? ` (${modelName(model)})` : ''}. ${modelSummary}`;
	};
</script>

<div class="w-full min-w-0 overflow-hidden" bind:clientWidth={width}>
	<div
		class="mx-auto grid grid-flow-col"
		style="width: min(100%, {gridWidth}); gap: {GAP_PX}px; aspect-ratio: {columns} / 7; grid-template-columns: repeat({columns}, minmax(0, 1fr)); grid-template-rows: repeat(7, minmax(0, 1fr));"
	>
		{#each cells as entry}
			{#if entry}
				<Tooltip content={tooltipFor(entry)}>
					<div
						class="h-full w-full rounded-[0.125rem] {modelPalette(topItem(entry))[
							intensity(entry)
						]}"
						role="img"
						aria-label={tooltipFor(entry)}
					></div>
				</Tooltip>
			{:else}
				<div class="h-full w-full"></div>
			{/if}
		{/each}
	</div>

	{#if showMonths}
		<div
			class="mx-auto mt-2 grid text-[0.6875rem] leading-none text-base-500 dark:text-base-400"
			style="width: min(100%, {gridWidth}); column-gap: {GAP_PX}px; grid-template-columns: repeat({columns}, minmax(0, 1fr));"
		>
			{#each monthLabels as month}
				<div class="truncate" style="grid-column: {month.column} / span {month.span};">
					{month.label}
				</div>
			{/each}
		</div>
	{/if}
</div>
