<script lang="ts">
	import { config, settings } from '$lib/stores';
	import { inboxCount } from '$lib/stores/inbox';
	export let className = '-top-1 text-[0.5625rem]';
</script>

{#if $config?.features?.enable_notifications && $inboxCount > 0}
	<span
		aria-hidden="true"
		class="pointer-events-none absolute -end-1.5 flex h-3 min-w-3 items-center justify-center rounded-full {($settings?.highContrastMode ??
		false)
			? 'bg-sky-700'
			: 'bg-sky-500'} px-px font-semibold leading-none tabular-nums text-white ring-1 ring-base-50 dark:ring-base-950 {className}"
		>{$inboxCount}</span
	>
{/if}
