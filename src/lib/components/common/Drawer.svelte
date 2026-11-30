<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { flyAndScale } from '$lib/utils/transitions';
	import { fade, fly, slide } from 'svelte/transition';
	import * as FocusTrap from 'focus-trap';
	import { settings } from '$lib/stores';
	import { matchKeybinding, Shortcut } from '$lib/shortcuts';

	const SWIPE_SLOP = 8;
	const AXIS_RATIO = 1.2;
	const FLICK_VELOCITY = 0.55;
	const SETTLE_MS = 210;
	// Matches the touch delay of long-press drags such as note page reordering.
	const LONG_PRESS_MS = 200;

	export let show = false;
	export let className = '';
	export let zIndexClass = 'z-999';
	export let panelStyle = '';
	export let backdropStyle = '';
	export let swipeSide: 'left' | 'right' | undefined = undefined;
	export let onClose = () => {};
	export let onRequestClose: (() => void) | null = null;
	export let ariaLabel: string | undefined = undefined;
	const requestClose = () => (onRequestClose ? onRequestClose() : (show = false));

	let modalElement = null;
	let mounted = false;
	let focusTrap: FocusTrap.FocusTrap | null = null;

	let panelElement: HTMLElement;
	let active = false;
	let locked = false;
	let startX = 0;
	let startY = 0;
	let startTime = 0;
	let lastY = 0;
	let lastTime = 0;
	let velocity = 0;
	let swipeOffset = 0;

	$: swipeStyle = swipeSide
		? ''
		: `${swipeOffset > 0 ? `transform: translateY(${swipeOffset}px); ` : ''}transition: ${
				locked ? 'none' : `transform ${SETTLE_MS}ms cubic-bezier(0.22, 1, 0.36, 1)`
			};`;

	const shouldSkipSwipe = (target: EventTarget | null) =>
		!(target instanceof Element) ||
		!!target.closest(
			'input, textarea, select, [role="menu"], [role="listbox"], [role="slider"], [contenteditable="true"], [data-swipe-no-gesture], .svelte-flow, .cm-editor'
		);

	const hasTextSelection = () => {
		const selection = window.getSelection();
		return !!selection && !selection.isCollapsed;
	};

	const canScrollUp = (target: Element) => {
		let element: Element | null = target;
		while (element && panelElement.contains(element)) {
			const style = window.getComputedStyle(element);
			if (/(auto|scroll|overlay)/.test(style.overflowY) && element.scrollTop > 0) return true;
			element = element.parentElement;
		}
		return false;
	};

	const cancelSwipe = () => {
		active = false;
		locked = false;
		swipeOffset = 0;
	};

	const handleTouchStart = (e: TouchEvent) => {
		if (
			swipeSide ||
			e.touches.length !== 1 ||
			shouldSkipSwipe(e.target) ||
			canScrollUp(e.target as Element)
		) {
			return;
		}

		active = true;
		locked = false;
		startX = e.touches[0].clientX;
		startY = e.touches[0].clientY;
		startTime = e.timeStamp;
		lastY = startY;
		lastTime = e.timeStamp;
		velocity = 0;
	};

	const handleTouchMove = (e: TouchEvent) => {
		if (!active) {
			return;
		}
		if (e.touches.length !== 1) {
			cancelSwipe();
			return;
		}

		const touch = e.touches[0];
		const dx = touch.clientX - startX;
		const dy = touch.clientY - startY;

		if (!locked) {
			if (hasTextSelection() || e.timeStamp - startTime > LONG_PRESS_MS) {
				cancelSwipe();
				return;
			}

			if (Math.abs(dx) < SWIPE_SLOP && Math.abs(dy) < SWIPE_SLOP) {
				return;
			}

			if (dy < Math.abs(dx) * AXIS_RATIO) {
				cancelSwipe();
				return;
			}

			locked = true;
		}

		e.preventDefault();

		const elapsed = Math.max(1, e.timeStamp - lastTime);
		velocity = (touch.clientY - lastY) / elapsed;
		lastY = touch.clientY;
		lastTime = e.timeStamp;

		swipeOffset = Math.max(0, dy);
	};

	const handleTouchEnd = () => {
		if (!locked) {
			active = false;
			return;
		}

		let shouldClose = swipeOffset > panelElement.offsetHeight * 0.35;

		if (velocity > FLICK_VELOCITY) {
			shouldClose = true;
		} else if (velocity < -FLICK_VELOCITY) {
			shouldClose = false;
		}

		cancelSwipe();
		if (shouldClose) requestClose();
	};

	const handleKeyDown = (event: KeyboardEvent) => {
		if (event.isComposing || event.keyCode === 229) return;
		if (
			(event.key === 'Escape' ||
				($settings?.keyboardShortcuts !== false &&
					matchKeybinding(event) === Shortcut.CLOSE_MODAL)) &&
			isTopModal()
		) {
			requestClose();
		}
	};

	const isTopModal = () => {
		const modals = document.getElementsByClassName('modal');
		return modals.length && modals[modals.length - 1] === modalElement;
	};

	let handleOutsideInteraction: ((event: Event) => void) | undefined;
	let handleModalFocusIn: (() => void) | undefined;
	const release = () => {
		focusTrap?.deactivate();
		focusTrap = null;
		if (handleOutsideInteraction) {
			document.removeEventListener('pointerdown', handleOutsideInteraction, true);
			window.removeEventListener('focusin', handleOutsideInteraction, true);
		}
		if (handleModalFocusIn) modalElement?.removeEventListener('focusin', handleModalFocusIn);
	};

	onMount(() => {
		mounted = true;
	});

	$: if (show && modalElement) {
		if (modalElement.parentElement !== document.body) document.body.appendChild(modalElement);
		if (!focusTrap) {
			focusTrap = FocusTrap.createFocusTrap(modalElement, {
				escapeDeactivates: false,
				allowOutsideClick: true,
				fallbackFocus: modalElement
			});
			focusTrap.activate();

			handleOutsideInteraction = (e) => {
				if (
					focusTrap &&
					modalElement &&
					e.target instanceof Node &&
					!modalElement.contains(e.target) &&
					(e.type === 'pointerdown' ||
						(e.target instanceof Element &&
							e.target.closest('[role="menu"], [role="listbox"], [role="combobox"]')))
				) {
					focusTrap.pause();
				} else if (
					focusTrap &&
					modalElement &&
					e.target instanceof Element &&
					modalElement.compareDocumentPosition(e.target) & Node.DOCUMENT_POSITION_PRECEDING &&
					!e.target.closest('[data-sonner-toast]')
				) {
					focusTrap.unpause();
				}
			};
			handleModalFocusIn = () => {
				if (focusTrap) {
					focusTrap.unpause();
				}
			};
			document.addEventListener('pointerdown', handleOutsideInteraction, true);
			window.addEventListener('focusin', handleOutsideInteraction, true);
			modalElement.addEventListener('focusin', handleModalFocusIn);
		}
		window.addEventListener('keydown', handleKeyDown);
		document.body.style.overflow = 'hidden';
	} else if (modalElement) {
		onClose();
		release();
		window.removeEventListener('keydown', handleKeyDown);

		if (document.body.contains(modalElement)) {
			document.body.removeChild(modalElement);
			document.body.style.overflow = 'unset';
		}
	}

	onDestroy(() => {
		release();
		window.removeEventListener('keydown', handleKeyDown);
		show = false;
		if (modalElement) {
			if (document.body.contains(modalElement)) {
				document.body.removeChild(modalElement);
				document.body.style.overflow = 'unset';
			}
		}
	});
</script>

<!-- svelte-ignore a11y-click-events-have-key-events -->
<!-- svelte-ignore a11y-no-static-element-interactions -->
{#if show}
	<div
		bind:this={modalElement}
		aria-modal="true"
		aria-label={ariaLabel}
		role="dialog"
		tabindex="-1"
		data-swipe-panel={swipeSide}
		class="modal fixed right-0 bottom-0 left-0 {zIndexClass} flex h-screen max-h-[100dvh] w-full justify-center overflow-hidden overscroll-contain {swipeSide
			? ''
			: 'bg-base-1000/60'}"
		in:fly={{ y: swipeSide ? 0 : 100, duration: swipeSide ? 0 : 100 }}
		on:mousedown={requestClose}
	>
		{#if swipeSide}
			<div class="absolute inset-0 bg-base-1000" style={backdropStyle}></div>
		{/if}
		<div
			bind:this={panelElement}
			class="{swipeSide
				? 'relative'
				: ''} mt-auto w-full bg-base-50 dark:bg-base-900 dark:text-base-100 {className} scrollbar-hidden max-h-[100dvh] overflow-y-auto"
			style="{panelStyle}{swipeStyle}"
			on:mousedown={(e) => {
				e.stopPropagation();
			}}
			on:touchstart={handleTouchStart}
			on:touchmove|nonpassive={handleTouchMove}
			on:touchend={handleTouchEnd}
			on:touchcancel={cancelSwipe}
		>
			<slot />
		</div>
	</div>
{/if}

<style>
	.modal-content {
		animation: scaleUp 0.1s ease-out forwards;
	}

	@keyframes scaleUp {
		from {
			transform: scale(0.985);
			opacity: 0;
		}
		to {
			transform: scale(1);
			opacity: 1;
		}
	}
</style>
