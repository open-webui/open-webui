<script lang="ts">
	import { getContext } from 'svelte';
	import dayjs from 'dayjs';
	import { dueTone, formatDue } from '$lib/utils/tasks';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import CalendarIcon from '$lib/components/icons/Calendar.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let date: string | null;
	export let disabled = false;
	export let show = false;
	export let labeled = false;
	// Rows show nothing until a date is set; the rail and composer always show the control.
	export let hideEmpty = false;
	export let onChange: (date: string | null) => void;

	const day = (offset: number) => dayjs().add(offset, 'day').format('YYYY-MM-DD');
	const pick = (value: string | null) => {
		show = false;
		if (value !== date) onChange(value);
	};

	$: label = date ? formatDue(date) : $i18n.t('Due date');
</script>

{#if disabled || (hideEmpty && !date)}
	{#if date}
		<span class="shrink-0 text-xs tabular-nums {dueTone(date)}" title={$i18n.t('Due date')}
			>{label}</span
		>
	{/if}
{:else}
	<Dropdown bind:show align="start">
		<button
			type="button"
			class="flex h-6 shrink-0 items-center gap-1.5 rounded-md px-1 text-xs tabular-nums transition-colors hover:text-base-900 dark:hover:text-base-0 {date
				? dueTone(date)
				: 'text-base-400 dark:text-base-500'}"
			aria-label={date ? `${$i18n.t('Due date')}: ${label}` : $i18n.t('Set due date')}
		>
			{#if labeled || !date}<CalendarIcon className="size-3.5" strokeWidth="1.75" />{/if}
			{#if labeled || date}<span class="truncate">{label}</span>{/if}
		</button>
		<DropdownMenu slot="content" className="w-48">
			<button type="button" on:click={() => pick(day(0))}>{$i18n.t('Today')}</button>
			<button type="button" on:click={() => pick(day(1))}>{$i18n.t('Tomorrow')}</button>
			<button type="button" on:click={() => pick(day(7))}>{$i18n.t('Next week')}</button>
			<hr class="border-base-50/30 dark:border-base-800/30" />
			<div class="px-2 py-1">
				<input
					type="date"
					class="w-full bg-transparent text-xs outline-none"
					aria-label={$i18n.t('Due date')}
					value={date ?? ''}
					on:change={(event) => pick(event.currentTarget.value || null)}
				/>
			</div>
			{#if date}
				<hr class="border-base-50/30 dark:border-base-800/30" />
				<button type="button" on:click={() => pick(null)}>{$i18n.t('Clear')}</button>
			{/if}
		</DropdownMenu>
	</Dropdown>
{/if}
