<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext, onMount } from 'svelte';

	import { showSettings } from '$lib/stores';
	import { getUserDailyUsage, type UserDailyUsage } from '$lib/apis/users';
	import { formatNumber } from '$lib/utils';
	import UsageHeatmap from '$lib/components/chat/Settings/UsageHeatmap.svelte';

	const i18n: typeof i18nType = getContext('i18n');
	let usage: UserDailyUsage | null = null;

	onMount(async () => {
		usage = await getUserDailyUsage(getAccessToken()).catch(() => null);
	});
	$: today = usage?.heatmap.at(-1);
</script>

<button
	type="button"
	class="flex h-full w-full flex-col overflow-hidden px-5 py-2.5 text-start"
	aria-label={usage
		? `${$i18n.t('settings.personal.usage.title')}: ${$i18n.t('{{tokens}} tokens today', { tokens: formatNumber(today?.tokens ?? 0) })}, ${$i18n.t('{{count}} day streak', { count: usage.current_streak })}`
		: $i18n.t('settings.personal.usage.title')}
	on:click={() => showSettings.set('usage')}
>
	{#if usage}
		<span class="mb-1 flex h-5 w-full shrink-0 items-center justify-between gap-3 text-xs">
			<span class="truncate">
				{$i18n.t('{{tokens}} tokens today', { tokens: formatNumber(today?.tokens ?? 0) })}
			</span>
			<span class="shrink-0 text-base-400 dark:text-base-500">
				{$i18n.t('{{count}} day streak', { count: usage.current_streak })}
			</span>
		</span>
		<UsageHeatmap days={usage.heatmap} />
	{/if}
</button>
