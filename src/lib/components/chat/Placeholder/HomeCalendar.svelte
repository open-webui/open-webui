<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onMount } from 'svelte';

	import { getCalendarEvents, getCalendars, type CalendarEventModel } from '$lib/apis/calendar';
	import HomeTile from './HomeTile.svelte';

	/** How many rows the tile has room for. */
	export let rows: number;

	const i18n: typeof i18nType = getContext('i18n');
	const NS = 1_000_000;

	let colors: Record<string, string | null> = {};
	let events: CalendarEventModel[] | null = null;

	const load = async () => {
		const start = new Date(new Date().setHours(0, 0, 0, 0));
		const end = new Date(start);
		end.setDate(end.getDate() + 7);
		const [calendars, week] = await Promise.all([
			getCalendars(localStorage.token).catch(() => []),
			getCalendarEvents(localStorage.token, start.toISOString(), end.toISOString()).catch(() => [])
		]);
		colors = Object.fromEntries((calendars ?? []).map(({ id, color }) => [id, color]));
		// What is still to come. Automation runs are not something to attend.
		events = (week ?? [])
			.filter(
				(event) =>
					!event.meta?.automation_id &&
					(event.all_day || (event.end_at ?? event.start_at) / NS > Date.now())
			)
			.sort((a, b) => a.start_at - b.start_at);
	};
	onMount(load);

	// The time for today's events, the day for later ones.
	const when = ({ start_at, all_day }: CalendarEventModel) => {
		const date = new Date(start_at / NS);
		const today = date.getTime() < new Date().setHours(24, 0, 0, 0);
		if (!today) return date.toLocaleDateString($i18n.language, { weekday: 'short' });
		if (all_day) return $i18n.t('All day');
		return date.toLocaleTimeString($i18n.language, { hour: 'numeric', minute: '2-digit' });
	};
</script>

<!-- Home may stay open for days. -->
<svelte:document on:visibilitychange={() => !document.hidden && load()} />

<HomeTile
	title={$i18n.t('Calendar')}
	href="/calendar"
	aside={new Date().toLocaleDateString($i18n.language, {
		weekday: 'short',
		month: 'short',
		day: 'numeric'
	})}
>
	{#each (events ?? []).slice(0, rows) as event (event.instance_id ?? event.id)}
		<a
			href="/calendar?{new URLSearchParams({ event: event.id })}"
			class="flex h-[1.6875rem] items-center gap-2"
		>
			<span class="w-14 shrink-0 text-xs tabular-nums text-base-400 dark:text-base-500"
				>{when(event)}</span
			>
			<span
				class="h-4 w-0.5 shrink-0 rounded-full"
				style="background: {event.color || colors[event.calendar_id] || '#3b82f6'}"
			></span>
			<span dir="auto" class="truncate">{event.title}</span>
		</a>
	{:else}
		{#if events}
			<p class="text-base-400 dark:text-base-500">{$i18n.t('No upcoming events')}</p>
		{/if}
	{/each}
</HomeTile>
