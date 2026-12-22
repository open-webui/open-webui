<script lang="ts">
	import { getContext } from 'svelte';
	import dayjs from 'dayjs';
	import { formatDue } from '$lib/utils/tasks';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import CalendarIcon from '$lib/components/icons/Calendar.svelte';
	import DatePicker from '$lib/components/common/DatePicker.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let date: string | null;
	export let disabled = false;
	export let show = false;
	export let labeled = false;
	// Rows show nothing until a date is set; the rail and composer always show the control.
	export let hideEmpty = false;
	// Only the icon turns red; the date keeps its usual color.
	export let overdue = false;
	export let onChange: (date: string | null) => void;

	const day = (offset: number) => dayjs().add(offset, 'day').format('YYYY-MM-DD');
	// Quick picks, each with the date it lands on; the week ends on Sunday, as the grid's does.
	$: quick = [
		[$i18n.t('Today'), day(0)],
		[$i18n.t('Tomorrow'), day(1)],
		[$i18n.t('End of this week'), day((7 - dayjs().day()) % 7)],
		// $i18n.t('Next week')
		[$i18n.t('In one week'), day(7)]
	];
	const pick = (value: string | null) => {
		show = false;
		if (value !== date) onChange(value);
	};

	$: label = date ? formatDue(date) : $i18n.t('Due date');
</script>

{#if disabled || (hideEmpty && !date)}
	{#if date}
		<span
			class="flex shrink-0 items-center gap-1.5 text-xs text-base-500 tabular-nums dark:text-base-400"
			title={$i18n.t('Due date')}
		>
			<CalendarIcon className="size-3.5 {overdue ? 'text-red-500' : ''}" strokeWidth="1.75" />
			{label}
		</span>
	{/if}
{:else}
	<Dropdown role="dialog" ariaLabel={$i18n.t('Due date')} bind:show align="start">
		<button
			type="button"
			class="flex h-6 shrink-0 items-center gap-1.5 rounded-md px-1 text-xs tabular-nums transition-colors hover:text-base-900 dark:hover:text-base-0 {date
				? 'text-base-500 dark:text-base-400'
				: 'text-base-400 dark:text-base-500'}"
			aria-label={date ? `${$i18n.t('Due date')}: ${label}` : $i18n.t('Set due date')}
		>
			<CalendarIcon className="size-3.5 {overdue ? 'text-red-500' : ''}" strokeWidth="1.75" />
			{#if labeled || date}<span class="truncate">{label}</span>{/if}
		</button>
		<DropdownMenu slot="content" className="w-60">
			<div role="menu" class="dropdown-items">
				{#each quick as [label, value]}
					<button type="button" on:click={() => pick(value)}>
						<CalendarIcon className="size-3.5 shrink-0 text-base-400" strokeWidth="1.75" />
						<span class="flex-1 text-start">{label}</span>
						<span class="text-xs text-base-400 tabular-nums dark:text-base-500"
							>{dayjs(value).locale($i18n.language).format('ddd, MMM D')}</span
						>
					</button>
				{/each}
			</div>
			<hr class="border-base-50/30 dark:border-base-800/30" />
			<DatePicker value={date} onSelect={pick} />
			{#if date}
				<hr class="border-base-50/30 dark:border-base-800/30" />
				<div role="menu" class="dropdown-items">
					<button type="button" on:click={() => pick(null)}>{$i18n.t('Clear')}</button>
				</div>
			{/if}
		</DropdownMenu>
	</Dropdown>
{/if}
