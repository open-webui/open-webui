<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onMount } from 'svelte';
	import dayjs from 'dayjs';
	import utc from 'dayjs/plugin/utc';
	import timezone from 'dayjs/plugin/timezone';

	import { timeZoneCity } from '$lib/utils/timezones';

	dayjs.extend(utc);
	dayjs.extend(timezone);

	/** A time zone, such as "Asia/Dubai", or "local" for the one the computer is in, wherever it goes. */
	export let id: string;
	/** The tile's size in grid steps. */
	export let w: number;
	export let h: number;
	/** A face with hands instead of digits. */
	export let analog = false;

	const i18n: typeof i18nType = getContext('i18n');

	let now = new Date();
	onMount(() => {
		let timer: ReturnType<typeof setTimeout>;
		// On the minute, as the clock on the computer changes.
		const tick = () => {
			now = new Date();
			timer = setTimeout(tick, 60_000 - (now.getTime() % 60_000));
		};
		tick();
		return () => clearTimeout(timer);
	});

	$: local = id === 'local';
	// Read again every minute, as it changes on a trip.
	const localTimeZone = (_now: Date) => Intl.DateTimeFormat().resolvedOptions().timeZone;
	$: timeZone = local ? localTimeZone(now) : id;
	// The city of one's own time zone may be far from where one is.
	$: name = local ? $i18n.t('Local time') : timeZoneCity(id);
	$: there = dayjs(now).tz(timeZone);
	$: hours = (there.utcOffset() - dayjs(now).utcOffset()) / 60;
	$: difference = local
		? ''
		: !hours
			? $i18n.t('Same time as you')
			: hours > 0
				? $i18n.t('{{hours}}h ahead', { hours })
				: $i18n.t('{{hours}}h behind', { hours: -hours });
	$: time = now.toLocaleTimeString($i18n.language, {
		timeZone,
		hour: 'numeric',
		minute: '2-digit'
	});
	$: date = now.toLocaleDateString($i18n.language, {
		timeZone,
		weekday: 'short',
		month: 'short',
		day: 'numeric'
	});

	$: night = there.hour() < 6 || there.hour() >= 18;
	// Room for numerals.
	$: large = w > 1 && h > 1;

	const muted = 'text-base-400 dark:text-base-500';
</script>

{#snippet hand(length: number, angle: number)}
	<g transform="rotate({angle} 50 50)" class="stroke-current" stroke-linecap="round">
		{#if large}
			<!-- Thin where it leaves the middle, so the two hands stay apart when they are close. -->
			<line x1="50" y1="50" x2="50" y2="38" stroke-width="1.75" />
			<line x1="50" y1="39" x2="50" y2={50 - length} stroke-width="4.5" />
		{:else}
			<line x1="50" y1="50" x2="50" y2={50 - length} stroke-width="6" />
		{/if}
	</g>
{/snippet}

{#snippet face()}
	<!-- Light by day and dark by night there. -->
	<svg
		viewBox="0 0 100 100"
		class="block h-full w-full {night ? 'text-base-0' : 'text-base-900'}"
		role="img"
		aria-label={time}
	>
		<circle
			cx="50"
			cy="50"
			r="49"
			class={night
				? 'fill-base-900 stroke-base-900 dark:fill-base-850 dark:stroke-base-700'
				: 'fill-base-0 stroke-base-200 dark:fill-base-100 dark:stroke-base-100'}
		/>
		{#if large}
			{#each { length: 12 } as _, index}
				{@const angle = ((index + 1) * Math.PI) / 6}
				<text
					x={50 + 39 * Math.sin(angle)}
					y={50 - 39 * Math.cos(angle)}
					text-anchor="middle"
					dominant-baseline="central"
					class="fill-current text-[10px]">{index + 1}</text
				>
			{/each}
		{/if}
		{@render hand(large ? 22 : 21, (there.hour() % 12) * 30 + there.minute() / 2)}
		{@render hand(large ? 32 : 36, there.minute() * 6)}
		<circle cx="50" cy="50" r={large ? 2.75 : 4} class="fill-current" />
	</svg>
{/snippet}

<!-- What a small tile leaves out is in its tooltip. -->
<section
	class="h-full overflow-hidden"
	title={[name, time, date, difference].filter(Boolean).join(', ')}
>
	{#if analog && w > h}
		<div class="flex h-full items-center gap-3 py-2 {w > 2 ? 'px-5' : 'px-2'}">
			<div class="aspect-square h-full shrink-0">{@render face()}</div>
			<div class="min-w-0 text-xs {muted}">
				<h3 class="truncate text-base-800 dark:text-base-200">{name}</h3>
				{#if h > 1 || local}<p class="truncate">{date}</p>{/if}
				<p class="truncate">{difference}</p>
			</div>
		</div>
	{:else if analog}
		<div class="flex h-full flex-col items-center gap-1 {w > 1 ? 'px-5 py-2.5' : 'px-1 py-1'}">
			<div class="min-h-0 w-full flex-1">{@render face()}</div>
			<h3 class="max-w-full truncate {w > 1 ? 'text-xs' : 'text-[0.625rem] leading-3'} {muted}">
				{name}
			</h3>
		</div>
	{:else if w === 1}
		<div class="flex h-full flex-col items-center justify-center px-1">
			<h3 class="max-w-full truncate text-[0.625rem] leading-4 {muted}">{name}</h3>
			<div class="text-sm whitespace-nowrap tabular-nums">{time}</div>
		</div>
	{:else}
		<div class="px-5 py-2.5">
			<h3 class="truncate text-xs {muted} {h > 1 ? 'mb-1 leading-5' : 'leading-4'}">
				{name}
			</h3>
			<div class="text-2xl whitespace-nowrap tabular-nums">{time}</div>
			{#if h > 1}
				<p class="mt-1 text-xs {muted}">{date}<br />{difference}</p>
			{/if}
		</div>
	{/if}
</section>
