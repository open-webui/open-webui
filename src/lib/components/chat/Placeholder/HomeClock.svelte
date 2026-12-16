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

	const secondsNow = () => (Date.now() % 60_000) / 1000;
	$: night = there.hour() < 6 || there.hour() >= 18;
	// Numbers need more than the smallest tile, and minutes two steps each way.
	$: tiny = w === 1 && h === 1;
	$: large = w > 1 && h > 1;

	const muted = 'text-base-400 dark:text-base-500';
</script>

{#snippet mark(angle: number, length: number, className: string)}
	<line
		x1="50"
		y1="4"
		x2="50"
		y2={4 + length}
		transform="rotate({angle} 50 50)"
		class="stroke-current {className}"
	/>
{/snippet}

{#snippet hand(angle: number, length: number, width: number)}
	<line
		x1="50"
		y1="50"
		x2="50"
		y2={50 - length}
		stroke-width={width}
		stroke-linecap="round"
		transform="rotate({angle} 50 50)"
		class="stroke-current"
	/>
{/snippet}

{#snippet face()}
	<!-- Light by day and dark by night there, as the iPhone's world clock is. -->
	<svg
		viewBox="0 0 100 100"
		class="block h-full w-full {night ? 'text-white' : 'text-black'}"
		role="img"
		aria-label={time}
	>
		<circle
			cx="50"
			cy="50"
			r="49.5"
			class={night
				? 'fill-base-900 dark:fill-base-800'
				: 'fill-white stroke-base-200 dark:stroke-none'}
		/>
		{#if tiny}
			{#each { length: 12 } as _, index}
				{@render mark(index * 30, index % 3 ? 5 : 8, 'stroke-[2.5]')}
			{/each}
		{:else}
			{#if large}
				{#each { length: 60 } as _, index}
					{@render mark(index * 6, index % 5 ? 1.5 : 3, 'stroke-1 opacity-50')}
				{/each}
			{/if}
			{#each { length: 12 } as _, index}
				{@const angle = ((index + 1) * Math.PI) / 6}
				{@const radius = large ? 36 : 39.5}
				<text
					x={50 + radius * Math.sin(angle)}
					y={50 - radius * Math.cos(angle)}
					text-anchor="middle"
					dominant-baseline="central"
					class="fill-current font-semibold {large ? 'text-[11px]' : 'text-[13.5px]'}"
					>{index + 1}</text
				>
			{/each}
		{/if}
		{@render hand((there.hour() % 12) * 30 + there.minute() / 2, 26, large ? 3.5 : 5)}
		{@render hand(there.minute() * 6, 42, large ? 2.5 : 3.5)}
		<circle cx="50" cy="50" r={large ? 3.25 : 4} class="fill-current" />
		<!-- Set again every minute, so it can't drift, and from the clock itself, as `now` may be most of a minute old. -->
		{#key now}
			<g
				class="second fill-amber-500 stroke-amber-500 motion-reduce:hidden"
				style="animation-delay: -{secondsNow()}s"
			>
				<line x1="50" y1="59" x2="50" y2="5" stroke-width={large ? 1 : 1.75} />
				<circle cx="50" cy="50" r={large ? 1.5 : 2} />
			</g>
		{/key}
	</svg>
{/snippet}

<!-- What a small tile leaves out is in its tooltip. -->
<section
	class="h-full overflow-hidden"
	title={[name, time, date, difference].filter(Boolean).join(', ')}
>
	{#if analog && w > h}
		<!-- The dial starts where other widgets' titles do, so a column of them lines up whatever their text. -->
		<div class="flex h-full items-center ps-5 pe-1 {large ? 'gap-4 py-5' : 'gap-3 py-2'}">
			<div class="aspect-square h-full shrink-0">{@render face()}</div>
			<div class="min-w-0 text-xs {muted}">
				<h3 class="truncate text-base-800 dark:text-base-200 {large ? 'mb-0.5 text-sm' : ''}">
					{name}
				</h3>
				{#if h > 1 || local}<p class="truncate">{date}</p>{/if}
				{#if difference}<p class="truncate">{difference}</p>{/if}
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

<style>
	.second {
		transform-origin: 50px 50px;
		animation: sweep 60s linear infinite;
	}

	@keyframes sweep {
		to {
			transform: rotate(360deg);
		}
	}
</style>
