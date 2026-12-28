<script lang="ts">
	import { getContext } from 'svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import StatusDetails from '../StatusDetails.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	let show = false;
	export let showLabel = false;
	export let usage: {
		estimated_tokens?: number;
		tokens?: number;
		context_window?: number | null;
		threshold?: number | null;
	};

	$: formatter = new Intl.NumberFormat($i18n.language, {
		notation: 'compact',
		maximumFractionDigits: 1
	});
	$: tokens = usage.estimated_tokens ?? usage.tokens ?? 0;
	// The compaction threshold can be smaller than the model's context window.
	$: capacity = usage.context_window ?? usage.threshold ?? 0;
	$: percent = capacity > 0 ? (tokens / capacity) * 100 : null;
	$: summary =
		percent === null
			? $i18n.t('{{tokens}} tokens', { tokens: formatter.format(tokens) })
			: $i18n.t('{{percent}}% context used', { percent: Math.round(percent) });
	$: label = `${$i18n.t('Context')} ${
		percent === null
			? summary
			: `${formatter.format(tokens)} / ${formatter.format(capacity)} (${Math.round(percent)}%)`
	}`;
</script>

{#if tokens > 0}
	<Dropdown
		bind:show
		role="dialog"
		ariaLabel={$i18n.t('Context')}
		side="top"
		align={showLabel ? 'start' : 'end'}
		visualViewportAware
	>
		<Tooltip
			content={show ? '' : label}
			className={showLabel ? 'flex min-w-0 max-w-[50%]' : 'flex shrink-0'}
		>
			<button
				type="button"
				aria-label={label}
				class="focus-ring flex h-7 items-center justify-center rounded-lg transition-colors hover:bg-base-50/40 dark:hover:bg-base-800/40 {showLabel
					? 'min-w-0 gap-1.5 px-1.5 text-[0.8125rem]'
					: 'w-7'} {percent !== null && percent >= 95
					? 'text-red-600 dark:text-red-400'
					: percent !== null && percent >= 80
						? 'text-amber-600 dark:text-amber-400'
						: 'text-base-500 dark:text-base-400'}"
			>
				<svg
					class="size-4 shrink-0 -rotate-90"
					viewBox="0 0 20 20"
					fill="none"
					stroke="currentColor"
					stroke-width="2.5"
					aria-hidden="true"
				>
					<circle cx="10" cy="10" r="7.5" opacity="0.3" />
					{#if percent !== null}
						<circle
							cx="10"
							cy="10"
							r="7.5"
							pathLength="100"
							stroke-dasharray={`${Math.min(percent, 100)} 100`}
						/>
					{/if}
				</svg>
				{#if showLabel}
					<span class="truncate">{summary}</span>
				{/if}
			</button>
		</Tooltip>
		<div
			slot="content"
			class="app-dropdown-menu w-72 max-w-[calc(100vw-1rem)] rounded-xl border border-base-100 bg-base-0 px-3 py-2 shadow-lg dark:border-base-800 dark:bg-base-850"
		>
			<StatusDetails contextUsage={usage} contextOnly />
		</div>
	</Dropdown>
{/if}
