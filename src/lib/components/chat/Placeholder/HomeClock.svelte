<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onMount } from 'svelte';
	import dayjs from 'dayjs';
	import utc from 'dayjs/plugin/utc';
	import timezone from 'dayjs/plugin/timezone';

	import { timeZoneCity } from '$lib/utils/timezones';
	import HomeTile from './HomeTile.svelte';

	dayjs.extend(utc);
	dayjs.extend(timezone);

	/** A time zone, such as "Asia/Dubai". */
	export let id: string;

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

	$: hours = (dayjs(now).tz(id).utcOffset() - dayjs(now).utcOffset()) / 60;
	$: difference = !hours
		? $i18n.t('Same time as you')
		: hours > 0
			? $i18n.t('{{hours}}h ahead', { hours })
			: $i18n.t('{{hours}}h behind', { hours: -hours });
</script>

<HomeTile title={timeZoneCity(id)}>
	<div class="text-2xl whitespace-nowrap tabular-nums">
		{now.toLocaleTimeString($i18n.language, { timeZone: id, hour: 'numeric', minute: '2-digit' })}
	</div>
	<p class="mt-1 text-xs text-base-400 dark:text-base-500">
		{now.toLocaleDateString($i18n.language, {
			timeZone: id,
			weekday: 'short',
			month: 'short',
			day: 'numeric'
		})}
		<br />{difference}
	</p>
</HomeTile>
