<script lang="ts">
	import { getContext } from 'svelte';
	import { settings } from '$lib/stores';

	const i18n = getContext('i18n');

	export let currentDate: Date = new Date();
	export let onDateSelect: (date: Date) => void = () => {};

	$: miniMonth = currentDate.getMonth();
	$: miniYear = currentDate.getFullYear();

	$: miniMonthStart = new Date(miniYear, miniMonth, 1);
	$: miniCalStart = (() => {
		const d = new Date(miniMonthStart);
		d.setDate(d.getDate() - d.getDay());
		return d;
	})();

	$: miniDays = (() => {
		const days: Date[] = [];
		const d = new Date(miniCalStart);
		for (let i = 0; i < 42; i++) {
			days.push(new Date(d));
			d.setDate(d.getDate() + 1);
		}
		return days;
	})();

	$: miniMonthNames = [
		'January',
		'February',
		'March',
		'April',
		'May',
		'June',
		'July',
		'August',
		'September',
		'October',
		'November',
		'December'
	];

	function isToday(d: Date): boolean {
		return d.toDateString() === new Date().toDateString();
	}

	$: isSelected = (d: Date): boolean => d.toDateString() === currentDate.toDateString();

	function navigateMini(delta: number) {
		if (miniMonth + delta > 11) {
			miniMonth = 0;
			miniYear++;
		} else if (miniMonth + delta < 0) {
			miniMonth = 11;
			miniYear--;
		} else {
			miniMonth += delta;
		}
	}
</script>

<div>
	<div class="flex items-center justify-between px-1 mb-1.5 mt-1.5">
		<div class="text-[0.6875rem] font-normal">{miniMonthNames[miniMonth]} {miniYear}</div>
		<div class="flex items-center gap-0.5">
			<button
				class="{($settings?.highContrastMode ?? false)
					? 'p-1.5'
					: 'p-0.5'} rounded hover:bg-base-100 dark:hover:bg-base-800 transition"
				aria-label={$i18n.t('Previous month')}
				on:click={() => navigateMini(-1)}
			>
				<svg
					xmlns="http://www.w3.org/2000/svg"
					fill="none"
					viewBox="0 0 24 24"
					stroke-width="2"
					stroke="currentColor"
					class="size-3"
					><path
						stroke-linecap="round"
						stroke-linejoin="round"
						d="M15.75 19.5 8.25 12l7.5-7.5"
					/></svg
				>
			</button>
			<button
				class="{($settings?.highContrastMode ?? false)
					? 'p-1.5'
					: 'p-0.5'} rounded hover:bg-base-100 dark:hover:bg-base-800 transition"
				aria-label={$i18n.t('Next month')}
				on:click={() => navigateMini(1)}
			>
				<svg
					xmlns="http://www.w3.org/2000/svg"
					fill="none"
					viewBox="0 0 24 24"
					stroke-width="2"
					stroke="currentColor"
					class="size-3"
					><path
						stroke-linecap="round"
						stroke-linejoin="round"
						d="m8.25 4.5 7.5 7.5-7.5 7.5"
					/></svg
				>
			</button>
		</div>
	</div>

	<div
		class="grid grid-cols-7 text-center text-[0.5625rem] text-base-400 dark:text-base-500 mb-0.5"
	>
		{#each ['S', 'M', 'T', 'W', 'T', 'F', 'S'] as d}
			<div class="py-0.5">{d}</div>
		{/each}
	</div>

	<div class="grid grid-cols-7 text-center text-[0.625rem]">
		{#each miniDays as day}
			<button
				class="w-6 h-6 flex items-center justify-center rounded-full transition
					{day.getMonth() !== miniMonth ? 'text-base-300 dark:text-base-600' : ''}
					{isToday(day)
					? ($settings?.highContrastMode ?? false)
						? 'bg-blue-600 text-white'
						: 'bg-blue-500 text-white'
					: isSelected(day)
						? 'bg-base-100 dark:bg-base-800'
						: 'hover:bg-base-50 dark:hover:bg-base-850'}"
				on:click={() => onDateSelect(day)}
			>
				{day.getDate()}
			</button>
		{/each}
	</div>
</div>
