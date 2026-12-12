<script lang="ts">
	import { getContext, onDestroy, onMount } from 'svelte';

	const i18n: any = getContext('i18n');

	export let open = false;
	export let side: 'left' | 'right' = 'right';
	export let width = 350;
	export let minWidth = 300;
	export let maxWidth: number | null = null;
	export let minSiblingWidth = 0;
	export let closeOnDragBelowMinWidth = false;
	export let storageKey = '';
	export let subtleDivider = false;
	// Lets className size the panel instead, with no resizing.
	export let fill = false;
	export let className = '';
	export let resizerId = 'controls-resizer';
	export let portalTarget: string | null = null;
	export let onClose: () => void = () => {};

	const portal = (node: HTMLElement) => {
		const target = portalTarget ? document.getElementById(portalTarget) : null;
		if (!target) return;
		target.appendChild(node);
		return { destroy: () => node.remove() };
	};

	let panelElement: HTMLDivElement | null = null;
	let isResizing = false;
	let activePointerId: number | null = null;
	let activeResizer: HTMLElement | null = null;
	let startClientX = 0;
	let startWidth = 0;

	const getMaxWidth = () => {
		const siblingMaxWidth =
			minSiblingWidth > 0 && panelElement?.parentElement
				? Math.max(0, panelElement.parentElement.clientWidth - minSiblingWidth)
				: null;

		if (maxWidth === null) {
			return siblingMaxWidth;
		}
		return siblingMaxWidth === null ? maxWidth : Math.min(maxWidth, siblingMaxWidth);
	};

	const clamp = (value: number) => {
		const resolvedMaxWidth = getMaxWidth();
		const minimum = resolvedMaxWidth === null ? minWidth : Math.min(minWidth, resolvedMaxWidth);
		const clampedToMin = Math.max(minimum, value);
		return resolvedMaxWidth === null ? clampedToMin : Math.min(resolvedMaxWidth, clampedToMin);
	};

	const persistWidth = () => {
		if (storageKey) {
			localStorage.setItem(storageKey, String(width));
		}
	};

	const close = () => {
		open = false;
		onClose();
	};

	const resizeStartHandler = (e: PointerEvent) => {
		if (!open) return;

		e.preventDefault();
		isResizing = true;
		activePointerId = e.pointerId;
		activeResizer = e.currentTarget as HTMLElement;
		activeResizer.setPointerCapture?.(e.pointerId);
		startClientX = e.clientX;
		startWidth = width;
		document.body.style.userSelect = 'none';
	};

	const resizeEndHandler = (e?: PointerEvent) => {
		if (!isResizing) return;
		if (e && activePointerId !== null && e.pointerId !== activePointerId) return;

		isResizing = false;
		if (activePointerId !== null) {
			if (activeResizer?.hasPointerCapture?.(activePointerId)) {
				activeResizer.releasePointerCapture(activePointerId);
			}
		}
		activePointerId = null;
		activeResizer = null;
		document.body.style.userSelect = '';
		persistWidth();
	};

	const resizeHandler = (endClientX: number) => {
		// In RTL the panels swap screen edges, so screen X runs against the width.
		const dx = (endClientX - startClientX) * (document.documentElement.dir === 'rtl' ? -1 : 1);
		const nextWidth = side === 'right' ? startWidth - dx : startWidth + dx;
		if (closeOnDragBelowMinWidth && nextWidth < minWidth) {
			close();
			resizeEndHandler();
			return;
		}
		width = clamp(nextWidth);
	};

	const resizeKeyHandler = (e: KeyboardEvent) => {
		if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;

		e.preventDefault();
		const delta =
			(e.key === 'ArrowLeft' ? -10 : 10) * (document.documentElement.dir === 'rtl' ? -1 : 1);
		width = clamp(width + (side === 'right' ? -delta : delta));
		persistWidth();
	};

	onMount(() => {
		if (!storageKey) return;

		const stored = localStorage.getItem(storageKey);
		const storedWidth = Number(stored);
		if (stored !== null && Number.isFinite(storedWidth) && storedWidth > 0) {
			width = clamp(storedWidth);
		}
	});

	$: if (open && !fill && panelElement) {
		const clampedWidth = clamp(width);
		if (clampedWidth !== width) {
			width = clampedWidth;
		}
	}

	onDestroy(() => {
		if (isResizing) {
			document.body.style.userSelect = '';
		}
	});
</script>

<svelte:window
	on:pointermove={(e) => {
		if (!isResizing) return;
		if (activePointerId !== null && e.pointerId !== activePointerId) return;
		resizeHandler(e.clientX);
	}}
	on:resize={() => {
		if (open && !fill) width = clamp(width);
	}}
	on:pointerup={resizeEndHandler}
	on:pointercancel={resizeEndHandler}
/>

{#if open}
	{#if side === 'right' && !fill}
		<!-- svelte-ignore a11y_no_noninteractive_element_interactions, a11y_no_noninteractive_tabindex -->
		<div
			class="relative flex items-center justify-center group border-s border-base-50 dark:border-base-850/30 hover:border-base-200 dark:hover:border-base-800 transition z-20 bg-transparent p-0 appearance-none {subtleDivider
				? 'border-transparent! outline-none!'
				: ''}"
			id={resizerId}
			use:portal
			on:pointerdown={resizeStartHandler}
			on:keydown={resizeKeyHandler}
			role="separator"
			tabindex="0"
			aria-label={$i18n.t('Resize panel')}
			aria-orientation="vertical"
			aria-valuenow={width}
			aria-valuemin={minWidth}
			aria-valuemax={maxWidth ?? undefined}
		>
			{#if subtleDivider}
				<span
					aria-hidden="true"
					class="pointer-events-none absolute h-8 w-0.5 rounded-full bg-base-300 dark:bg-base-600 transition-opacity {isResizing
						? 'opacity-100'
						: 'opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100'}"
				></span>
			{/if}
			<span
				class="absolute -start-1.5 -end-1.5 -top-0 -bottom-0 z-20 cursor-col-resize bg-transparent"
				style="touch-action: none;"
			></span>
		</div>
	{/if}

	<div
		use:portal
		bind:this={panelElement}
		class={className}
		style={fill ? undefined : `width: ${width}px; flex: 0 0 ${width}px;`}
	>
		<slot />
	</div>

	{#if side === 'left' && !fill}
		<!-- svelte-ignore a11y_no_noninteractive_element_interactions, a11y_no_noninteractive_tabindex -->
		<div
			class="relative flex items-center justify-center group border-e border-base-50 dark:border-base-850/30 hover:border-base-200 dark:hover:border-base-800 transition z-20 bg-transparent p-0 appearance-none {subtleDivider
				? 'border-transparent! outline-none!'
				: ''}"
			id={resizerId}
			use:portal
			on:pointerdown={resizeStartHandler}
			on:keydown={resizeKeyHandler}
			role="separator"
			tabindex="0"
			aria-label={$i18n.t('Resize panel')}
			aria-orientation="vertical"
			aria-valuenow={width}
			aria-valuemin={minWidth}
			aria-valuemax={maxWidth ?? undefined}
		>
			{#if subtleDivider}
				<span
					aria-hidden="true"
					class="pointer-events-none absolute h-8 w-0.5 rounded-full bg-base-300 dark:bg-base-600 transition-opacity {isResizing
						? 'opacity-100'
						: 'opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100'}"
				></span>
			{/if}
			<span
				class="absolute -start-1.5 -end-1.5 -top-0 -bottom-0 z-20 cursor-col-resize bg-transparent"
				style="touch-action: none;"
			></span>
		</div>
	{/if}
{/if}
