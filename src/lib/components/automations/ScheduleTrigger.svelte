<script lang="ts">
	import DateField from '$lib/components/common/DateField.svelte';
	import type i18nType from '$lib/i18n';
	import { getContext } from 'svelte';
	import dayjs from 'dayjs';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Check from '$lib/components/icons/Check.svelte';

	const i18n: typeof i18nType = getContext('i18n');

	/** HOURLY, DAILY, WEEKLY or MONTHLY repeat; ONCE and CUSTOM come from the trigger's kind. */
	export let frequency = 'DAILY';
	export let interval = 1;
	export let hour = 9;
	export let minute = 0;
	export let selectedDays: string[] = [];
	export let monthDay = 1;
	/** Anchors the repeat. */
	export let startDate = dayjs().format('YYYY-MM-DD');
	/** The start shown for a stored rule saved without one, such as the automation's created date. */
	export let fallbackStart = '';
	// The shown fallback stays out of the rule until a date is picked.
	let startFromFallback = false;
	export let onceDate = '';
	export let onceTime = '09:00';
	export let customRrule = '';

	export let onChange: () => void = () => {};

	$: UNITS = [
		{ key: 'HOURLY', label: $i18n.t('hour', { count: interval }) },
		{ key: 'DAILY', label: $i18n.t('day', { count: interval }) },
		{ key: 'WEEKLY', label: $i18n.t('week', { count: interval }) },
		{ key: 'MONTHLY', label: $i18n.t('month', { count: interval }) }
	];

	$: DAYS = [
		{ key: 'MO', label: $i18n.t('Mo', { context: 'day_of_week' }) },
		{ key: 'TU', label: $i18n.t('Tu', { context: 'day_of_week' }) },
		{ key: 'WE', label: $i18n.t('We', { context: 'day_of_week' }) },
		{ key: 'TH', label: $i18n.t('Th', { context: 'day_of_week' }) },
		{ key: 'FR', label: $i18n.t('Fr', { context: 'day_of_week' }) },
		{ key: 'SA', label: $i18n.t('Sa', { context: 'day_of_week' }) },
		{ key: 'SU', label: $i18n.t('Su', { context: 'day_of_week' }) }
	];

	// Without BYDAY a weekly rule runs on its start date's weekday, the others on every day.
	$: defaultDays =
		frequency === 'WEEKLY'
			? [['SU', 'MO', 'TU', 'WE', 'TH', 'FR', 'SA'][dayjs(startDate).day()]]
			: DAYS.map((day) => day.key);
	$: activeDays = selectedDays.length ? selectedDays : defaultDays;
	$: daysLabel =
		activeDays.length === DAYS.length
			? $i18n.t('all days')
			: sameDays(activeDays, ['MO', 'TU', 'WE', 'TH', 'FR'])
				? $i18n.t('weekdays')
				: sameDays(activeDays, ['SA', 'SU'])
					? $i18n.t('weekends')
					: DAYS.filter((day) => activeDays.includes(day.key))
							.map((day) => day.label)
							.join(', ');

	let showDays = false;

	const sameDays = (a: string[], b: string[]) =>
		a.length === b.length && a.every((x) => b.includes(x));

	const toggleDay = (key: string) => {
		const days = activeDays.includes(key)
			? activeDays.filter((x) => x !== key)
			: [...activeDays, key];
		if (!days.length) return;
		selectedDays = sameDays(days, defaultDays)
			? []
			: DAYS.map((day) => day.key).filter((x) => days.includes(x));
		onChange();
	};

	let lastVisualFrequency = 'DAILY';
	let prevFrequency = 'DAILY';

	$: if (frequency !== 'CUSTOM') {
		lastVisualFrequency = frequency;
	}

	$: if (frequency === 'ONCE' && !onceDate) {
		const soon = new Date(Date.now() + 5 * 60_000);
		onceDate = dayjs(soon).format('YYYY-MM-DD');
		onceTime = dayjs(soon).format('HH:mm');
	}

	$: {
		if (frequency === 'CUSTOM' && prevFrequency !== 'CUSTOM') {
			customRrule = build(lastVisualFrequency);
		}
		prevFrequency = frequency;
	}

	const pad = (n: number) => String(n).padStart(2, '0');

	const build = (freq: string): string => {
		if (freq === 'ONCE') {
			const dt = onceDate.replace(/-/g, '') + 'T' + onceTime.replace(/:/g, '') + '00';
			return `DTSTART:${dt}\nRRULE:FREQ=DAILY;COUNT=1`;
		}
		const parts = [`FREQ=${freq}`];
		if (interval > 1) parts.push(`INTERVAL=${interval}`);
		if (freq !== 'MONTHLY' && selectedDays.length) {
			parts.push(`BYDAY=${selectedDays.join(',')}`);
		}
		if (freq === 'MONTHLY') {
			parts.push(`BYMONTHDAY=${monthDay}`);
		}
		if (freq !== 'HOURLY') {
			parts.push(`BYHOUR=${hour}`);
		}
		parts.push(`BYMINUTE=${minute}`);
		// Hourly repeats count from midnight of the start date.
		const start = `${startDate.replace(/-/g, '')}T${freq === 'HOURLY' ? '00' : pad(hour)}${pad(minute)}00`;
		return `${startFromFallback ? '' : `DTSTART:${start}\n`}RRULE:${parts.join(';')}`;
	};

	export const buildRrule = (): string => (frequency === 'CUSTOM' ? customRrule : build(frequency));

	export const parseRrule = (s: string) => {
		const match = s.match(/DTSTART[^:]*:(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})/i);
		if (/COUNT=1(?!\d)/.test(s)) {
			frequency = 'ONCE';
			prevFrequency = 'ONCE';
			if (match) {
				onceDate = `${match[1]}-${match[2]}-${match[3]}`;
				onceTime = `${match[4]}:${match[5]}`;
			}
			return;
		}
		const parts: Record<string, string> = {};
		s.split(/\s+/)
			.filter((line) => !line.toUpperCase().startsWith('DTSTART'))
			.join('')
			.replace('RRULE:', '')
			.split(';')
			.forEach((p) => {
				const [k, v] = p.split('=');
				if (k && v) parts[k] = v;
			});
		const freq = parts.FREQ || 'DAILY';
		if (
			!['HOURLY', 'DAILY', 'WEEKLY', 'MONTHLY'].includes(freq) ||
			parts.COUNT ||
			parts.UNTIL ||
			parts.BYHOUR?.includes(',') ||
			parts.BYMINUTE?.includes(',') ||
			parts.BYMONTHDAY?.includes(',')
		) {
			frequency = 'CUSTOM';
			prevFrequency = 'CUSTOM';
			customRrule = s;
			return;
		}
		frequency = freq;
		prevFrequency = freq;
		interval = parseInt(parts.INTERVAL || '1');
		hour = parseInt(parts.BYHOUR || match?.[4] || '9');
		minute = parseInt(parts.BYMINUTE || match?.[5] || '0');
		selectedDays = parts.BYDAY ? parts.BYDAY.split(',') : [];
		monthDay = parseInt(parts.BYMONTHDAY || '1');
		startFromFallback = !match;
		startDate = match
			? `${match[1]}-${match[2]}-${match[3]}`
			: fallbackStart || dayjs().format('YYYY-MM-DD');
	};

	// Bare values inside the editor's label | value rows.
	const fieldClass =
		'h-6 bg-transparent px-1 text-xs text-base-700 outline-hidden dark:text-base-300 dark:[color-scheme:dark]';
	const wordClass = 'text-xs text-base-400 dark:text-base-500';
</script>

<div class="flex min-w-0 flex-col">
	<div class="flex min-h-7 flex-wrap items-center gap-x-1">
		{#if frequency === 'CUSTOM'}
			<input
				aria-label={$i18n.t('Custom schedule')}
				type="text"
				bind:value={customRrule}
				placeholder="RRULE:FREQ=DAILY;BYHOUR=9;BYMINUTE=0"
				class="{fieldClass} -ms-1 min-w-0 flex-1 font-mono text-[0.6875rem] placeholder:text-base-400 dark:placeholder:text-base-600"
				on:input={onChange}
			/>
		{:else if frequency === 'ONCE'}
			<DateField
				bind:value={onceDate}
				min={dayjs().format('YYYY-MM-DD')}
				ariaLabel={$i18n.t('Date')}
				className="{fieldClass} -ms-1"
				onChange={() => onChange()}
			/>
			<span class={wordClass}>{$i18n.t('at')}</span>
			<input
				aria-label={$i18n.t('Time')}
				type="time"
				bind:value={onceTime}
				class={fieldClass}
				on:input={onChange}
			/>
		{:else}
			<span class={wordClass}>{$i18n.t('Starting')}</span>
			<DateField
				value={startDate}
				ariaLabel={$i18n.t('Start date')}
				className={fieldClass}
				onChange={(value) => {
					startDate = value;
					startFromFallback = false;
					onChange();
				}}
			/>
			<span class={wordClass}>{$i18n.t('every')}</span>
			<input
				aria-label={$i18n.t('Interval')}
				type="number"
				min={1}
				value={interval}
				class="{fieldClass} w-7 text-center [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
				on:input={(e) => {
					interval = Math.max(1, parseInt(e.currentTarget.value) || 1);
					onChange();
				}}
			/>
			<select
				aria-label={$i18n.t('Repeat')}
				class="{fieldClass} cursor-pointer appearance-none"
				bind:value={frequency}
				on:change={onChange}
			>
				{#each UNITS as unit (unit.key)}
					<option value={unit.key}>{unit.label}</option>
				{/each}
			</select>
			<span class={wordClass}>{$i18n.t('on')}</span>
			{#if frequency === 'MONTHLY'}
				<span class={wordClass}>{$i18n.t('day', { count: 1 })}</span>
				<input
					aria-label={$i18n.t('Day')}
					type="number"
					min={1}
					max={31}
					value={monthDay}
					class="{fieldClass} w-7 text-center [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
					on:input={(e) => {
						monthDay = Math.min(31, Math.max(1, parseInt(e.currentTarget.value) || 1));
						onChange();
					}}
				/>
			{:else}
				<Dropdown bind:show={showDays} align="start" sideOffset={4}>
					<button
						type="button"
						aria-label={`${$i18n.t('Days')}: ${daysLabel}`}
						class="{fieldClass} text-start">{daysLabel}</button
					>
					<div slot="content">
						<DropdownMenu className="min-w-[9.375rem]">
							{#each DAYS as day, i (day.key)}
								<button
									role="menuitemcheckbox"
									aria-checked={activeDays.includes(day.key)}
									type="button"
									class="flex h-7 w-full select-none items-center gap-2 rounded-lg px-2 text-xs transition hover:bg-base-50/40 dark:hover:bg-base-0/4"
									on:click={() => toggleDay(day.key)}
								>
									<span class="flex-1 text-start"
										>{dayjs()
											.day((i + 1) % 7)
											.format('dddd')}</span
									>
									{#if activeDays.includes(day.key)}
										<Check className="size-3 text-base-500 dark:text-base-400" />
									{/if}
								</button>
							{/each}
						</DropdownMenu>
					</div>
				</Dropdown>
			{/if}
			{#if frequency !== 'HOURLY'}
				<span class={wordClass}>{$i18n.t('at')}</span>
				<input
					aria-label={$i18n.t('Time')}
					type="time"
					value={`${pad(hour)}:${pad(minute)}`}
					class={fieldClass}
					on:input={(e) => {
						if (!e.currentTarget.value) return;
						const [h, m] = e.currentTarget.value.split(':').map(Number);
						hour = h;
						minute = m;
						onChange();
					}}
				/>
			{/if}
		{/if}
	</div>
</div>
