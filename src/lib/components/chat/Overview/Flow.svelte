<script>
	import { createEventDispatcher } from 'svelte';
	import { getContext } from 'svelte';

	const dispatch = createEventDispatcher();
	const i18n = getContext('i18n');

	import { theme } from '$lib/stores';
	import { Background, SvelteFlow, BackgroundVariant, useSvelteFlow } from '@xyflow/svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import AlignVertical from '$lib/components/icons/AlignVertical.svelte';
	import AlignHorizontal from '$lib/components/icons/AlignHorizontal.svelte';
	import FitView from '$lib/components/icons/FitView.svelte';
	import Minus from '$lib/components/icons/Minus.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import Pin from '$lib/components/icons/Pin.svelte';
	import PinSlash from '$lib/components/icons/PinSlash.svelte';

	export let nodes;
	export let nodeTypes;
	export let edges;
	export let setLayoutDirection;
	export let layoutDirection = 'vertical';
	export let pinned = false;

	const MIN_ZOOM = 0.001;
	const MAX_ZOOM = 2;

	const flow = useSvelteFlow();
	const { viewport } = flow;

	// As in the canvas toolbar.
	const buttonClass =
		'inline-flex h-7 min-w-7 shrink-0 items-center justify-center rounded-md p-1.5 transition disabled:opacity-30';
	const idleClass = 'text-base-500 hover:bg-base-100 dark:text-base-400 dark:hover:bg-base-800';
	const activeClass = 'bg-base-100 text-base-900 dark:bg-base-800 dark:text-base-0';
</script>

<SvelteFlow
	{nodes}
	{nodeTypes}
	{edges}
	fitView
	minZoom={MIN_ZOOM}
	maxZoom={MAX_ZOOM}
	colorMode={$theme.includes('dark')
		? 'dark'
		: $theme === 'system'
			? window.matchMedia('(prefers-color-scheme: dark)').matches
				? 'dark'
				: 'light'
			: 'light'}
	nodesConnectable={false}
	nodesDraggable={false}
	on:nodeclick={(e) => dispatch('nodeclick', e.detail)}
	oninit={() => {
		console.log('Flow initialized');
	}}
>
	<Background variant={BackgroundVariant.Dots} />
</SvelteFlow>

<div
	class="absolute bottom-3 left-1/2 z-20 flex w-max max-w-[calc(100%-1.5rem)] -translate-x-1/2 items-center gap-0.5 overflow-x-auto scrollbar-none rounded-xl border border-base-100 bg-base-0/90 p-1 backdrop-blur dark:border-base-850 dark:bg-base-950/90"
>
	{#each [{ id: 'vertical', label: $i18n.t('Vertical Layout'), icon: AlignVertical }, { id: 'horizontal', label: $i18n.t('Horizontal Layout'), icon: AlignHorizontal }] as item (item.id)}
		<Tooltip content={item.label}>
			<button
				type="button"
				class="{buttonClass} {layoutDirection === item.id ? activeClass : idleClass}"
				aria-label={item.label}
				aria-pressed={layoutDirection === item.id}
				on:click={() => setLayoutDirection(item.id)}
			>
				<svelte:component this={item.icon} className="size-3.5" />
			</button>
		</Tooltip>
	{/each}
	<Tooltip content={pinned ? $i18n.t('Viewport Pinned') : $i18n.t('Viewport Unpinned')}>
		<button
			type="button"
			class="{buttonClass} {pinned ? activeClass : idleClass}"
			aria-label={$i18n.t('Viewport Pinned')}
			aria-pressed={pinned}
			on:click={() => (pinned = !pinned)}
		>
			{#if pinned}
				<Pin className="size-3.5" />
			{:else}
				<PinSlash className="size-3.5" />
			{/if}
		</button>
	</Tooltip>

	<div class="mx-1 h-5 w-px shrink-0 bg-base-100 dark:bg-base-800"></div>
	<Tooltip content={$i18n.t('Zoom out')}>
		<button
			type="button"
			class="{buttonClass} {idleClass}"
			aria-label={$i18n.t('Zoom out')}
			disabled={$viewport.zoom <= MIN_ZOOM}
			on:click={() => flow.zoomOut({ duration: 150 })}
		>
			<Minus className="size-3.5" strokeWidth="1.5" />
		</button>
	</Tooltip>
	<Tooltip content={$i18n.t('Zoom in')}>
		<button
			type="button"
			class="{buttonClass} {idleClass}"
			aria-label={$i18n.t('Zoom in')}
			disabled={$viewport.zoom >= MAX_ZOOM}
			on:click={() => flow.zoomIn({ duration: 150 })}
		>
			<Plus className="size-3.5" strokeWidth="1.5" />
		</button>
	</Tooltip>
	<Tooltip content={$i18n.t('Fit to view')}>
		<button
			type="button"
			class="{buttonClass} {idleClass}"
			aria-label={$i18n.t('Fit to view')}
			on:click={() => flow.fitView({ duration: 200, maxZoom: 1 })}
		>
			<FitView className="size-3.5" strokeWidth="1.5" />
		</button>
	</Tooltip>
</div>
