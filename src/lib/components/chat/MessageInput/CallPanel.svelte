<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { createEventDispatcher, getContext, onDestroy, onMount, tick } from 'svelte';
	import { config, mobile, voiceCall } from '$lib/stores';
	import { createFloatingPanel } from '$lib/utils/floatingPanel';
	import { focusIfLost } from '$lib/utils/listFocus';
	import type { RealtimeCall } from '$lib/utils/realtime';
	import CallOverlay from './CallOverlay.svelte';
	import BridgeCallOverlay from './CallOverlay/BridgeCallOverlay.svelte';
	import { toast } from 'svelte-sonner';

	const i18n = getContext<any>('i18n');
	export let bridge: RealtimeCall;
	export let callMode = 'current';
	export let files: any[];
	export let submitPrompt: Function;
	export let stopResponse: Function;
	export let modelId: string;
	export let chatId: string;
	export let chatStreaming = false;
	export let eventTarget: EventTarget;
	let started = false;
	let returnFocus: HTMLElement | null = null;
	// Above every dialog and menu, and just below toasts, which report the call's own errors.
	const zIndex = 999999990;
	// A small screen starts with the small window, so that the chat stays readable.
	let minimized = $mobile;
	let minHeight = 184;
	let hasAvatar = false;
	// The avatar stands on the page by itself, and the controls show when it is pointed at.
	let windowless = false;
	// An avatar stands at the bottom of the page. On a small screen that would cover the message box.
	$: atBottom = hasAvatar && !$mobile;
	// The full window's controls need this much width. The avatar alone can be narrower.
	const minWidth = 256;
	// Touch cannot hover, so a tap shows the controls for a while.
	let revealed = false;
	let touched = false;
	let revealTimer: ReturnType<typeof setTimeout> | undefined;
	const reveal = () => {
		revealed = true;
		clearTimeout(revealTimer);
		revealTimer = setTimeout(() => (revealed = false), 4000);
	};
	const { position, size, floating, dragHandle, resizeHandle, endedDrag } = createFloatingPanel(
		() => 12,
		{
			min: () => ({ width: windowless ? 160 : minWidth, height: minHeight }),
			storageKey: 'callWindow'
		}
	);
	// They reach a little outside the window. Edges before corners, so that the corners are on top.
	const handles = [
		['n', 'inset-x-0 -top-1 h-2.5 cursor-ns-resize'],
		['s', 'inset-x-0 -bottom-1 h-2.5 cursor-ns-resize'],
		['w', 'inset-y-0 -left-1 w-2.5 cursor-ew-resize'],
		['e', 'inset-y-0 -right-1 w-2.5 cursor-ew-resize'],
		['nw', '-left-1 -top-1 size-4 cursor-nwse-resize'],
		['ne', '-right-1 -top-1 size-4 cursor-nesw-resize'],
		['sw', '-bottom-1 -left-1 size-6 cursor-nesw-resize'],
		['se', '-bottom-1 -right-1 size-6 cursor-nwse-resize']
	];
	// An error and its Retry button need the full window.
	// Until it starts, the bridge can still hold the last call's error.
	$: callError = started && bridge?.error;
	$: if (callError) minimized = false;
	const dispatch = createEventDispatcher();

	const close = () => {
		voiceCall.set(false);
		dispatch('close');
	};

	onMount(() => {
		returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
		callMode =
			bridge?.connected || bridge?.connecting || $config?.audio?.realtime?.enabled
				? 'bridge'
				: 'current';
		if (callMode === 'bridge') {
			void bridge.connect(getAccessToken());
		} else if ($config?.audio?.stt?.engine === 'web') {
			toast.error($i18n.t('Call feature is not supported when using Web STT engine'));
			close();
			return;
		}
		started = true;
	});

	onDestroy(() => {
		clearTimeout(revealTimer);
		tick().then(() => focusIfLost(returnFocus));
	});

	$: if (
		started &&
		callMode === 'bridge' &&
		!bridge?.connected &&
		!bridge?.connecting &&
		!bridge?.error
	)
		close();
</script>

{#if started}
	<!-- svelte-ignore a11y-click-events-have-key-events -->
	<!-- svelte-ignore a11y-no-noninteractive-element-interactions -->
	<div
		use:floating
		use:dragHandle={minimized}
		on:pointerdown|capture={(event) => (touched = event.pointerType !== 'mouse')}
		on:click|capture={(event) => {
			// Not on the press, which could then click a control that was still hidden.
			if (windowless && touched && event.detail) reveal();
			// The small window is dragged by any part of it, its buttons included.
			// A click from the keyboard has no detail, and never ends a drag.
			if (!minimized || !event.detail || !endedDrag()) return;
			event.preventDefault();
			event.stopPropagation();
		}}
		id="call-panel"
		class:windowless
		data-revealed={revealed || undefined}
		role="region"
		aria-label={$i18n.t('Voice call')}
		aria-describedby={minimized ? 'call-panel-move-hint' : undefined}
		tabindex="-1"
		style:left={$position ? `${$position.x}px` : undefined}
		style:top={$position ? `${$position.y}px` : undefined}
		style:right={$position ? 'auto' : undefined}
		style:width={!minimized && $size.width
			? `${windowless ? $size.width : Math.max(minWidth, $size.width)}px`
			: undefined}
		style:height={!minimized && $size.height ? `${$size.height}px` : undefined}
		style:min-height={minimized ? undefined : `min(${minHeight}px, calc(100dvh - 2.25rem))`}
		style:max-height={`calc(100dvh - ${$position || atBottom ? 2.25 : 4.25}rem)`}
		style:z-index={zIndex}
		class="fixed end-3 flex max-w-[calc(100vw-1.5rem)] text-base-700 outline-none dark:text-base-200 {atBottom &&
		!$position
			? 'bottom-6'
			: 'top-14'} {windowless
			? 'h-96 w-52 flex-col'
			: 'border border-base-100 bg-base-0/75 shadow-lg backdrop-blur-xl dark:border-base-800 dark:bg-base-850/75'} {minimized
			? 'w-64 cursor-grab touch-none items-center gap-0.5 rounded-full p-1.5 select-none active:cursor-grabbing'
			: windowless
				? ''
				: 'w-72 flex-col rounded-2xl'}"
	>
		<span id="call-panel-move-hint" class="sr-only">
			{$i18n.t('Use arrow keys to move.')}
			{#if !minimized}{$i18n.t('Use Shift and arrow keys to resize.')}{/if}
		</span>
		{#if !minimized}
			<button
				type="button"
				use:dragHandle
				aria-label={$i18n.t('Move')}
				aria-describedby="call-panel-move-hint"
				title={$i18n.t('Drag to move')}
				class="call-chrome group flex h-6 w-full shrink-0 cursor-grab touch-none items-center justify-center outline-none select-none active:cursor-grabbing"
			>
				<span
					class="h-1 w-8 rounded-full bg-base-200 transition-colors group-hover:bg-base-300 group-focus-visible:bg-base-500 dark:bg-base-700 dark:group-hover:bg-base-600 dark:group-focus-visible:bg-base-400"
				></span>
			</button>
		{/if}
		<div
			class="flex min-h-0 min-w-0 flex-1 flex-col {minimized || windowless
				? ''
				: 'overflow-y-auto rounded-b-2xl'}"
		>
			{#if callMode === 'bridge'}
				<BridgeCallOverlay
					{bridge}
					{modelId}
					{minimized}
					bind:minHeight
					bind:hasAvatar
					bind:windowless
					on:toggle={() => (minimized = !minimized)}
					on:close
				/>
			{:else}
				<CallOverlay
					bind:files
					{submitPrompt}
					{stopResponse}
					{modelId}
					{chatId}
					{chatStreaming}
					{eventTarget}
					{minimized}
					bind:minHeight
					bind:hasAvatar
					bind:windowless
					overlayZIndex={zIndex + 1}
					on:toggle={() => (minimized = !minimized)}
					on:close
				/>
			{/if}
		</div>
		{#if !minimized}
			{#each handles as [edges, className] (edges)}
				<div
					use:resizeHandle={edges}
					aria-hidden="true"
					class="absolute z-10 touch-none select-none {className}"
				></div>
			{/each}
			<svg
				class="call-chrome pointer-events-none absolute right-1.5 bottom-1.5 size-2.5 text-base-400 dark:text-base-500"
				viewBox="0 0 10 10"
				fill="none"
				stroke="currentColor"
				stroke-width="1.25"
				stroke-linecap="round"
				aria-hidden="true"
			>
				<path d="M9 2.5 2.5 9M9 6 6 9" />
			</svg>
		{/if}
	</div>
{/if}

<style>
	/* Anything marked `call-chrome`, here or in the call itself, hides until it is needed. */
	:global(#call-panel.windowless .call-chrome) {
		opacity: 0;
		pointer-events: none;
		transition: opacity 160ms ease;
	}
	:global(#call-panel.windowless[data-revealed] .call-chrome),
	:global(#call-panel.windowless:has(:focus-visible) .call-chrome) {
		opacity: 1;
		pointer-events: auto;
	}
	@media (hover: hover) {
		:global(#call-panel.windowless:hover .call-chrome) {
			opacity: 1;
			pointer-events: auto;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		:global(#call-panel.windowless .call-chrome) {
			transition: none;
		}
	}
</style>
