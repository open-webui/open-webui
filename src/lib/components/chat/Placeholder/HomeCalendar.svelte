<script lang="ts">
	import { settings } from '$lib/stores';
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext, onMount } from 'svelte';

	import { getCalendarEvents, getCalendars, type CalendarEventModel } from '$lib/apis/calendar';
	import { safeColor } from '$lib/utils';
	import HomeTile from './HomeTile.svelte';

	/** How many rows the tile has room for. */
	export let rows: number;
	/** Show the month on the right of what's next. */
	export let month: boolean;

	const i18n: typeof i18nType = getContext('i18n');
	const NS = 1_000_000;

	let colors: Record<string, string | null> = {};
	let events: CalendarEventModel[] | null = null;
	let today = new Date();

	const addDays = (date: Date, days: number) =>
		new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);

	// The month's weeks from Sunday, as the calendar page has them.
	const weeksOf = (date: Date) => {
		const first = new Date(date.getFullYear(), date.getMonth(), 1);
		const last = new Date(date.getFullYear(), date.getMonth() + 1, 0);
		const start = addDays(first, -first.getDay());
		const count = Math.ceil((first.getDay() + last.getDate()) / 7) * 7;
		return Array.from({ length: count }, (_, index) => addDays(start, index));
	};
	$: days = weeksOf(today);

	const load = async () => {
		today = new Date();
		const shown = weeksOf(today);
		// The month, and always a week ahead.
		const end = new Date(Math.max(+addDays(shown.at(-1)!, 1), +addDays(today, 7)));
		const [calendars, found] = await Promise.all([
			getCalendars(getAccessToken()).catch(() => []),
			getCalendarEvents(getAccessToken(), shown[0].toISOString(), end.toISOString()).catch(() => [])
		]);
		colors = Object.fromEntries((calendars ?? []).map(({ id, color }) => [id, color]));
		// Automation runs are not something to attend.
		events = (found ?? [])
			.filter((event) => !event.meta?.automation_id)
			.sort((a, b) => a.start_at - b.start_at);
	};
	onMount(load);

	const endOf = (event: CalendarEventModel) => (event.end_at ?? event.start_at) / NS;

	// What is still to come.
	$: next = (events ?? []).filter((event) =>
		event.all_day ? endOf(event) >= +addDays(today, 0) : endOf(event) > Date.now()
	);

	// The time for today's events, the day for later ones, and the date from a week on.
	$: when = ({ start_at, all_day }: CalendarEventModel) => {
		const date = new Date(start_at / NS);
		if (+date >= +addDays(today, 7))
			return date.toLocaleDateString($i18n.language, { month: 'short', day: 'numeric' });
		if (+date >= +addDays(today, 1))
			return date.toLocaleDateString($i18n.language, { weekday: 'short' });
		if (all_day) return $i18n.t('All day');
		return date.toLocaleTimeString($i18n.language, { hour: 'numeric', minute: '2-digit' });
	};
</script>

<!-- Home may stay open for days. -->
<svelte:document on:visibilitychange={() => !document.hidden && load()} />

<HomeTile
	title={$i18n.t('Calendar')}
	href="/calendar"
	aside={today.toLocaleDateString($i18n.language, {
		weekday: 'short',
		month: 'short',
		day: 'numeric'
	})}
>
	<div class="flex h-full gap-4">
		<!-- The times share one column, as wide as the longest. -->
		<div
			class="grid min-w-0 flex-1 grid-cols-[auto_auto_minmax(0,1fr)] content-start gap-x-2.5 overflow-hidden"
		>
			{#each next.slice(0, rows) as event (event.instance_id ?? event.id)}
				<a
					href="/calendar?{new URLSearchParams({ event: event.id })}"
					class="col-span-3 grid h-[1.6875rem] grid-cols-subgrid items-center"
				>
					<span class="text-xs whitespace-nowrap tabular-nums text-base-400 dark:text-base-500"
						>{when(event)}</span
					>
					<span
						class="h-4 w-0.5 rounded-full"
						style="background: {safeColor(event.color) ||
							safeColor(colors[event.calendar_id]) ||
							'#3b82f6'}"
					></span>
					<span dir="auto" class="truncate">{event.title}</span>
				</a>
			{:else}
				{#if events}
					<p class="col-span-3 text-base-400 dark:text-base-500">{$i18n.t('No upcoming events')}</p>
				{/if}
			{/each}
		</div>

		{#if month}
			<a
				href="/calendar"
				aria-label={today.toLocaleDateString($i18n.language, { month: 'long', year: 'numeric' })}
				class="grid shrink-0 grid-cols-7 text-center text-[0.625rem] leading-none h-full max-h-32 w-[8.25rem]"
				style="grid-auto-rows: minmax(0, 1fr)"
			>
				{#each days.slice(0, 7) as day (+day)}
					<span class="self-center text-base-400 dark:text-base-500">
						{day.toLocaleDateString($i18n.language, { weekday: 'narrow' })}
					</span>
				{/each}
				{#each days as day (+day)}
					{@const isToday = +day === +addDays(today, 0)}
					<span class="flex items-center justify-center">
						<span
							class="flex size-4 items-center justify-center rounded-full {isToday
								? ($settings?.highContrastMode ?? false)
									? 'bg-blue-600 text-white'
									: 'bg-blue-500 text-white'
								: day.getMonth() !== today.getMonth()
									? 'text-base-300 dark:text-base-600'
									: ''}">{day.getDate()}</span
						>
					</span>
				{/each}
			</a>
		{/if}
	</div>
</HomeTile>
