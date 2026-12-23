<script lang="ts">
	import { getContext } from 'svelte';
	const i18n = getContext<any>('i18n');
	import { createEventDispatcher } from 'svelte';
	import { settings } from '$lib/stores';
	import type { CalendarEventModel } from '$lib/apis/calendar';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	export let event: CalendarEventModel;
	export let calendarColor: string | null = null;
	export let calendarName: string | null = null;
	export let draggable = false;

	const dispatch = createEventDispatcher();
</script>

<Tooltip content="{event.title}{event.location ? ` · ${event.location}` : ''}">
	<button
		class="pointer-events-auto w-full text-start text-xs flex items-start gap-1.5 py-[0.0625rem] px-0.5 rounded-md
			{event.meta?.automation_id
			? ($settings?.highContrastMode ?? false)
				? 'opacity-80'
				: 'opacity-60'
			: ''}
			hover:bg-base-50 dark:hover:bg-base-800/50 transition truncate"
		{draggable}
		on:dragstart
		on:dragend
		on:click|stopPropagation={() => dispatch('click', event)}
	>
		<span
			class="shrink-0 size-[0.4375rem] rounded-full mt-[0.3125rem]"
			style="background-color: {event.color || calendarColor || '#3b82f6'};"
		></span>
		<span class="truncate">
			{#if !event.all_day}<span class="text-base-500 dark:text-base-400"
					>{new Date(event.start_at / 1_000_000)
						.toLocaleTimeString($i18n.language, { hour: 'numeric', minute: '2-digit' })
						.replace(' ', '')}</span
				>{/if}
			{event.title}
		</span>
		{#if calendarName}
			<span class="sr-only">, {calendarName}</span>
		{/if}
	</button>
</Tooltip>
