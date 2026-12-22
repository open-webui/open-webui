<script lang="ts">
	import { getContext, onMount, tick } from 'svelte';
	import dayjs from 'dayjs';
	import ChevronLeft from '$lib/components/icons/ChevronLeft.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import { mobile } from '$lib/stores';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	/** A month to pick a day from, as a plain date (YYYY-MM-DD). Render it inside a menu. */
	export let value: string | null = null;
	/** The earliest day that can be picked, if any. */
	export let min: string | null = null;
	export let onSelect: (value: string) => void;
	/** Focus the month's tab stop when it opens (not on phones). */
	export let autofocus = false;

	const today = dayjs().format('YYYY-MM-DD');
	const clamp = (date: string) => (!!min && date < min ? min : date);
	// The month's single tab stop; the arrow keys move it.
	let focusDate = clamp(value ?? today);
	let grid: HTMLElement;

	$: month = dayjs(focusDate).startOf('month');
	$: title = month.locale($i18n.language).format('MMMM YYYY');

	// Weeks start on Monday; the grid holds just the weeks this month touches.
	$: lead = (month.day() + 6) % 7;
	$: first = month.subtract(lead, 'day');
	$: days = Array.from({ length: Math.ceil((lead + month.daysInMonth()) / 7) * 7 }, (_, index) =>
		first.add(index, 'day')
	);
	$: weeks = Array.from({ length: days.length / 7 }, (_, index) =>
		days.slice(index * 7, index * 7 + 7)
	);
	$: weekdays = Array.from({ length: 7 }, (_, index) =>
		dayjs()
			.locale($i18n.language)
			.day((index + 1) % 7)
			.format('dd')
	);

	const moveFocus = async (date: string) => {
		focusDate = clamp(date);
		await tick();
		grid.querySelector<HTMLElement>(`[data-date="${focusDate}"]`)?.focus();
	};

	const navigate = (event: KeyboardEvent, day: dayjs.Dayjs, week: dayjs.Dayjs[]) => {
		const destinations: Record<string, dayjs.Dayjs> = {
			ArrowLeft: day.subtract(1, 'day'),
			ArrowRight: day.add(1, 'day'),
			ArrowUp: day.subtract(1, 'week'),
			ArrowDown: day.add(1, 'week'),
			Home: week[0],
			End: week[6],
			PageUp: day.subtract(1, 'month'),
			PageDown: day.add(1, 'month')
		};
		const next = destinations[event.key];
		if (!next) return;
		event.preventDefault();
		moveFocus(next.format('YYYY-MM-DD'));
	};

	const shiftMonth = (offset: number) =>
		(focusDate = clamp(dayjs(focusDate).add(offset, 'month').format('YYYY-MM-DD')));

	onMount(() => {
		if (autofocus && !$mobile) moveFocus(focusDate);
	});
</script>

<div class="px-1.5 pb-1.5">
	<div class="flex h-7 items-center justify-between ps-1">
		<span class="text-xs text-base-700 dark:text-base-200" aria-hidden="true">{title}</span>
		<div class="flex items-center">
			<button
				type="button"
				class="flex size-6 items-center justify-center rounded-md text-base-400 transition-colors hover:text-base-700 dark:text-base-500 dark:hover:text-base-200"
				aria-label={$i18n.t('Previous month')}
				on:click={() => shiftMonth(-1)}
			>
				<ChevronLeft className="size-3" strokeWidth="2" />
			</button>
			<button
				type="button"
				class="flex size-6 items-center justify-center rounded-md text-base-400 transition-colors hover:text-base-700 dark:text-base-500 dark:hover:text-base-200"
				aria-label={$i18n.t('Next month')}
				on:click={() => shiftMonth(1)}
			>
				<ChevronRight className="size-3" strokeWidth="2" />
			</button>
		</div>
	</div>

	<div bind:this={grid} class="text-center text-xs" role="grid" aria-label={title}>
		<div class="grid grid-cols-7 text-[0.6875rem] text-base-400 dark:text-base-500" role="row">
			{#each weekdays as weekday}
				<div class="flex h-7 items-center justify-center" role="columnheader">{weekday}</div>
			{/each}
		</div>
		<div class="flex flex-col gap-y-0.5" role="rowgroup">
			{#each weeks as week (week[0].valueOf())}
				<div class="grid grid-cols-7" role="row">
					{#each week as day (day.valueOf())}
						{@const iso = day.format('YYYY-MM-DD')}
						{@const selected = iso === value}
						{@const blocked = !!min && iso < min}
						<button
							type="button"
							role="gridcell"
							disabled={blocked}
							tabindex={iso === focusDate ? 0 : -1}
							data-date={iso}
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
							aria-selected={selected}
							on:keydown={(event) => navigate(event, day, week)}
							on:click={() => onSelect(iso)}>{day.date()}</button
						>
					{/each}
				</div>
			{/each}
		</div>
	</div>
</div>
