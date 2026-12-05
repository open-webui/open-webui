<script lang="ts">
	import { getContext } from 'svelte';
	import dayjs from 'dayjs';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	/** A month to pick a day from, as a plain date (YYYY-MM-DD). Render it inside a menu. */
	export let value: string | null = null;
	/** The earliest day that can be picked, if any. */
	export let min: string | null = null;
	export let onSelect: (value: string) => void;

	const today = dayjs().format('YYYY-MM-DD');
	let month = dayjs(value ?? undefined).startOf('month');

	// Weeks start on Monday; the grid holds just the weeks this month touches.
	$: lead = (month.day() + 6) % 7;
	$: first = month.subtract(lead, 'day');
	$: days = Array.from({ length: Math.ceil((lead + month.daysInMonth()) / 7) * 7 }, (_, index) =>
		first.add(index, 'day')
	);
	$: weekdays = Array.from({ length: 7 }, (_, index) =>
		dayjs()
			.locale($i18n.language)
			.day((index + 1) % 7)
			.format('dd')
	);
</script>

<div class="px-1.5 pb-1.5">
	<div class="flex h-7 items-center justify-between pl-1">
		<span class="text-xs text-base-700 dark:text-base-200"
			>{month.locale($i18n.language).format('MMMM YYYY')}</span
		>
		<div class="flex items-center">
			<button
				type="button"
				class="flex size-6 items-center justify-center rounded-md text-base-400 transition-colors hover:text-base-700 dark:text-base-500 dark:hover:text-base-200"
				aria-label={$i18n.t('Previous month')}
				on:click={() => (month = month.subtract(1, 'month'))}
			>
				<ChevronLeft className="size-3" strokeWidth="2" />
			</button>
			<button
				type="button"
				class="flex size-6 items-center justify-center rounded-md text-base-400 transition-colors hover:text-base-700 dark:text-base-500 dark:hover:text-base-200"
				aria-label={$i18n.t('Next month')}
				on:click={() => (month = month.add(1, 'month'))}
			>
				<ChevronRight className="size-3" strokeWidth="2" />
			</button>
		</div>
	</div>

	<div class="grid grid-cols-7 text-center text-[0.6875rem] text-base-400 dark:text-base-500">
		{#each weekdays as weekday}
			<div class="flex h-7 items-center justify-center">{weekday}</div>
		{/each}
	</div>

	<div class="grid grid-cols-7 gap-y-0.5 text-center text-xs" role="grid">
		{#each days as day (day.valueOf())}
			{@const iso = day.format('YYYY-MM-DD')}
			{@const selected = iso === value}
			{@const blocked = !!min && iso < min}
			<button
				type="button"
				disabled={blocked}
				class="mx-auto flex size-7 items-center justify-center rounded-lg tabular-nums transition-colors {selected
					? 'bg-base-100 text-base-900 dark:bg-base-800 dark:text-base-0'
					: blocked
						? 'cursor-default text-base-300 dark:text-base-600'
						: iso === today
							? 'bg-base-50 text-base-900 dark:bg-base-800/50 dark:text-base-0'
							: day.month() !== month.month()
								? 'text-base-300 hover:bg-base-50/60 dark:text-base-600 dark:hover:bg-base-800/60'
								: 'text-base-700 hover:bg-base-50/60 dark:text-base-200 dark:hover:bg-base-800/60'}"
				aria-label={day.locale($i18n.language).format('LL')}
				aria-pressed={selected}
				on:click={() => onSelect(iso)}>{day.date()}</button
			>
		{/each}
	</div>
</div>
