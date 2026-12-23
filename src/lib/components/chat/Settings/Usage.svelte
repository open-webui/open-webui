<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import fileSaver from 'file-saver';
	import { toast } from 'svelte-sonner';
	import { getContext, onMount, tick } from 'svelte';
	import type { Writable } from 'svelte/store';

	import {
		getUserUsage,
		type UserUsageHeatmapEntry,
		type UserUsageResponse
	} from '$lib/apis/users';
	import { models } from '$lib/stores';
	import { modelNameFromId } from '$lib/utils/machines';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import { formatNumber } from '$lib/utils';

	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import UserSettingSection from './UserSettingSection.svelte';
	import UserSettingRow from './UserSettingRow.svelte';
	import UsageExportCard from './UsageExportCard.svelte';
	import UsageHeatmap, { modelPalette } from './UsageHeatmap.svelte';

	const { saveAs } = fileSaver;
	const i18n: Writable<any> = getContext('i18n');

	type HeatmapMode = 'daily' | 'weekly' | 'cumulative';

	let usage: UserUsageResponse | null = null;
	let loading = true;
	let heatmapMode: HeatmapMode = 'daily';

	let exportYear = new Date().getFullYear();
	let exportUsage: UserUsageResponse | null = null;
	let exportCard: UsageExportCard;
	let exporting = false;

	$: modelNames = new Map(($models ?? []).map((model) => [model.id, model.name || model.id]));
	$: dailyHeatmap = usage?.heatmap ?? [];
	$: weeklyHeatmap = new Map((usage?.weekly_heatmap ?? []).map((entry) => [entry.date, entry]));
	$: cumulativeHeatmap = new Map(
		(usage?.cumulative_heatmap ?? []).map((entry) => [entry.date, entry])
	);
	$: heatmapData = buildDisplayHeatmap(dailyHeatmap, heatmapMode, weeklyHeatmap, cumulativeHeatmap);
	$: hasUsage = (usage?.totals.messages ?? 0) > 0 || (usage?.totals.lifetime_tokens ?? 0) > 0;
	$: firstYear = new Date((usage?.first_message_at ?? Date.now() / 1000) * 1000).getFullYear();
	$: exportYears = Array.from(
		{ length: new Date().getFullYear() - firstYear + 1 },
		(_, i) => new Date().getFullYear() - i
	);

	// Keep dynamically translated mode labels visible to i18next-parser.
	// $i18n.t('Daily'); $i18n.t('Weekly'); $i18n.t('Cumulative');
	const heatmapModes: Array<{ value: HeatmapMode; label: string }> = [
		{ value: 'daily', label: 'Daily' },
		{ value: 'weekly', label: 'Weekly' },
		{ value: 'cumulative', label: 'Cumulative' }
	];

	const loadUsage = async () => {
		loading = true;
		try {
			usage = await getUserUsage(getAccessToken());
		} catch (error) {
			console.error('Usage load failed:', error);
			usage = null;
		}
		loading = false;
	};

	const exportImage = async () => {
		if (exporting) return;
		exporting = true;
		const year = exportYear;
		try {
			exportUsage = await getUserUsage(getAccessToken(), {
				startDate: new Date(year, 0, 1).getTime() / 1000,
				endDate: new Date(year + 1, 0, 1).getTime() / 1000 - 1
			});
			await tick();
			saveAs(await exportCard.render(), `usage-${year}.png`);
		} catch (error) {
			console.error('Usage image export failed:', error);
			toast.error($i18n.t('Failed to export image'));
		}
		exportUsage = null;
		exporting = false;
	};

	const weekStart = (dateString: string) => {
		const date = new Date(`${dateString}T00:00:00`);
		const daysSinceMonday = (date.getDay() + 6) % 7;
		date.setDate(date.getDate() - daysSinceMonday);
		const month = `${date.getMonth() + 1}`.padStart(2, '0');
		const day = `${date.getDate()}`.padStart(2, '0');
		return `${date.getFullYear()}-${month}-${day}`;
	};

	const buildDisplayHeatmap = (
		data: UserUsageHeatmapEntry[],
		mode: HeatmapMode,
		weekly: Map<string, UserUsageHeatmapEntry>,
		cumulative: Map<string, UserUsageHeatmapEntry>
	) => {
		if (mode === 'daily') {
			return data;
		}

		return data.map((day) => {
			const aggregate =
				mode === 'weekly' ? weekly.get(weekStart(day.date)) : cumulative.get(day.date);
			return aggregate ? { ...aggregate, date: day.date } : day;
		});
	};

	const labelFor = (entry: UserUsageHeatmapEntry) =>
		heatmapMode === 'weekly'
			? `${$i18n.t('Week of')} ${weekStart(entry.date)}`
			: heatmapMode === 'cumulative'
				? `${$i18n.t('Through')} ${entry.date}`
				: entry.date;

	const formatDuration = (seconds: number) => {
		if (!seconds) return '0m';
		const days = Math.floor(seconds / 86400);
		const hours = Math.floor((seconds % 86400) / 3600);
		const minutes = Math.floor((seconds % 3600) / 60);

		if (days > 0) return `${days}d ${hours}h`;
		if (hours > 0) return `${hours}h ${minutes}m`;
		return `${minutes}m`;
	};

	const modelName = (id: string | null) => (id ? (modelNames.get(id) ?? modelNameFromId(id)) : '-');

	onMount(loadUsage);
</script>

<div id="tab-usage" class="flex h-full min-h-0 flex-col">
	<div class="sr-only" aria-live="polite" aria-atomic="true">
		{!loading && !usage ? $i18n.t('Failed to load usage') : ''}
	</div>

	{#if loading}
		<div class="flex flex-1 items-center justify-center">
			<Spinner className="size-5" />
		</div>
	{:else if !usage}
		<div class="flex flex-1 items-center justify-center text-xs text-base-500">
			{$i18n.t('Failed to load usage')}
		</div>
	{:else}
		<div class="scrollbar-hover min-h-0 flex-1 overflow-y-auto pe-1.5">
			<section class="w-full">
				<div class="mb-3 flex items-center justify-between gap-3">
					<h3 class="text-[0.8125rem] font-[450] text-base-900 dark:text-base-100">
						{$i18n.t('settings.personal.usage.sections.overview.title')}
					</h3>
					<div class="flex shrink-0 items-center gap-3">
						<SettingsSelect
							bind:value={exportYear}
							ariaLabel={$i18n.t('Year')}
							disabled={exporting}
						>
							{#each exportYears as year}
								<option value={year}>{year}</option>
							{/each}
						</SettingsSelect>
						<button
							type="button"
							class="text-xs text-base-500 transition-colors hover:text-base-900 disabled:opacity-50 dark:text-base-500 dark:hover:text-base-0"
							disabled={exporting}
							on:click={exportImage}
						>
							{$i18n.t('Download image')}
						</button>
					</div>
				</div>
				<div class="grid grid-cols-2 gap-x-6 gap-y-3 md:grid-cols-5">
					<div>
						<div class="text-sm text-base-900 dark:text-base-0">
							{formatNumber(usage.totals.lifetime_tokens)}
						</div>
						<div class="mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('Lifetime tokens')}
						</div>
					</div>
					<div>
						<div class="text-sm text-base-900 dark:text-base-0">
							{formatNumber(usage.totals.peak_daily_tokens)}
						</div>
						<div class="mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('Peak tokens')}
						</div>
					</div>
					<div>
						<div class="text-sm text-base-900 dark:text-base-0">
							{formatDuration(usage.totals.longest_chat_seconds)}
						</div>
						<div class="mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('Longest active chat')}
						</div>
					</div>
					<div>
						<div class="text-sm text-base-900 dark:text-base-0">
							{usage.totals.current_streak.toLocaleString()}
						</div>
						<div class="mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('Current streak')}
						</div>
					</div>
					<div>
						<div class="text-sm text-base-900 dark:text-base-0">
							{usage.totals.longest_streak.toLocaleString()}
						</div>
						<div class="mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('Longest streak')}
						</div>
					</div>
				</div>
			</section>

			<section class="mt-8 w-full">
				<div class="mb-3 flex min-w-0 items-center justify-between gap-3">
					<h3
						class="min-w-0 shrink truncate text-[0.8125rem] font-[450] text-base-900 dark:text-base-100"
					>
						{$i18n.t('Token activity')}
					</h3>
					<div
						class="flex min-w-0 max-w-[70%] shrink items-center gap-3 overflow-hidden whitespace-nowrap"
					>
						{#each heatmapModes as mode}
							<button
								type="button"
								aria-pressed={heatmapMode === mode.value}
								class="min-w-0 shrink truncate whitespace-nowrap text-xs transition-colors {heatmapMode ===
								mode.value
									? 'text-base-900 dark:text-base-0'
									: 'text-base-400 hover:text-base-700 dark:hover:text-base-200'}
								"
								on:click={() => {
									heatmapMode = mode.value;
								}}
							>
								{$i18n.t(mode.label)}
							</button>
						{/each}
					</div>
				</div>

				<div class="pb-1">
					<UsageHeatmap days={heatmapData} minColumns={26} showMonths {labelFor} />

					{#if usage.top_models.length > 0}
						<div
							class="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[0.6875rem] text-base-500 dark:text-base-400"
						>
							{#each usage.top_models.slice(0, 6) as model}
								<div class="flex min-w-0 items-center gap-1.5">
									<span class="size-2 shrink-0 rounded-[0.125rem] {modelPalette(model.model_id)[3]}"
									></span>
									<span class="max-w-28 truncate">{modelName(model.model_id)}</span>
								</div>
							{/each}
						</div>
					{/if}
				</div>
			</section>

			{#if !hasUsage}
				<UserSettingSection title={$i18n.t('settings.personal.usage.sections.activity.title')}>
					<div class="text-xs text-base-500 dark:text-base-400">
						{$i18n.t('No usage data found')}
					</div>
				</UserSettingSection>
			{:else}
				<UserSettingSection
					title={$i18n.t('settings.personal.usage.sections.activityInsights.title')}
				>
					<UserSettingRow label={$i18n.t('Models')}>
						<span class="text-xs text-base-900 dark:text-base-0">
							{usage.totals.models_used.toLocaleString()}
						</span>
					</UserSettingRow>
					<UserSettingRow label={$i18n.t('Average tokens per chat')}>
						<span class="text-xs text-base-900 dark:text-base-0">
							{formatNumber(usage.insights.average_tokens_per_chat)}
						</span>
					</UserSettingRow>
					<UserSettingRow label={$i18n.t('Average messages per active day')}>
						<span class="text-xs text-base-900 dark:text-base-0">
							{usage.insights.average_messages_per_active_day.toLocaleString()}
						</span>
					</UserSettingRow>
					<UserSettingRow label={$i18n.t('User messages')}>
						<span class="text-xs text-base-900 dark:text-base-0">
							{usage.totals.user_messages.toLocaleString()} · {usage.insights.user_message_share}%
						</span>
					</UserSettingRow>
					<UserSettingRow label={$i18n.t('Assistant messages')}>
						<span class="text-xs text-base-900 dark:text-base-0">
							{usage.totals.assistant_messages.toLocaleString()} · {usage.insights
								.assistant_message_share}%
						</span>
					</UserSettingRow>
					<UserSettingRow label={$i18n.t('Total chats')}>
						<span class="text-xs text-base-900 dark:text-base-0">
							{usage.totals.total_chats.toLocaleString()}
						</span>
					</UserSettingRow>
				</UserSettingSection>

				<UserSettingSection title={$i18n.t('settings.personal.usage.sections.topModels.title')}>
					{#if usage.top_models.length === 0}
						<div class="text-xs text-base-500 dark:text-base-400">
							{$i18n.t('No model usage found')}
						</div>
					{:else}
						{#each usage.top_models as model}
							<UserSettingRow label={modelName(model.model_id)}>
								<span class="text-xs text-base-500 dark:text-base-400">
									{model.messages.toLocaleString()}
									{$i18n.t('messages')} · {formatNumber(model.total_tokens)}
								</span>
							</UserSettingRow>
						{/each}
					{/if}
				</UserSettingSection>

				{#if usage.top_tools.length > 0}
					<UserSettingSection
						title={$i18n.t('settings.personal.usage.sections.mostUsedTools.title')}
					>
						{#each usage.top_tools as tool}
							<UserSettingRow label={tool.name}>
								<span class="text-xs text-base-500 dark:text-base-400">
									{tool.count.toLocaleString()}
									{$i18n.t('runs')}
								</span>
							</UserSettingRow>
						{/each}
					</UserSettingSection>
				{/if}
			{/if}

			<div class="mt-4 text-end text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('Token counts are estimates and may not reflect actual API usage')}
			</div>
		</div>
	{/if}
</div>

{#if exportUsage}
	<UsageExportCard bind:this={exportCard} usage={exportUsage} year={exportYear} {modelName} />
{/if}
