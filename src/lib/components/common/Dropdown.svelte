<script lang="ts">
	import { flyAndScale } from '$lib/utils/transitions';
	import { tick } from 'svelte';
	import { mobile } from '$lib/stores';

	/** Whether the dropdown is open */
	export let show = false;

	/** Side to open on: 'bottom' | 'top' */
	export let side = 'bottom';

	/** Alignment: 'start' | 'end' */
	export let align = 'start';

	/** Optional positioning anchor within a larger clickable trigger. */
	export let anchorElement: HTMLElement | null = null;

	/** Close when clicking outside */
	export let closeOnOutsideClick = true;

	/** Close action menus after selection. Submenu triggers prevent the default click. */
	export let closeOnSelect = false;

	/** Called when open/close state changes */
	export let onOpenChange: (state: boolean) => void = () => {};

	/** CSS classes for the dropdown content container */
	export let contentClass = '';

	const DEFAULT_MAX_HEIGHT = 'min(32rem, calc(100dvh - 2rem))';

	/** Max height for the dropdown content; undefined uses the default */
	export let maxHeight: string | undefined = undefined;
	$: effectiveMaxHeight = maxHeight ?? DEFAULT_MAX_HEIGHT;

	/** Side offset in px */
	export let sideOffset = 4;

	/** Position against the visual viewport, e.g. when the mobile keyboard is open */
	export let visualViewportAware = false;

	/** Stacking order of the content, for triggers inside something above the default */
	export let zIndex = 9999;

	export let role: 'menu' | 'dialog' = 'menu';
	export let ariaLabel: string | undefined = undefined;

	let triggerEl: HTMLElement | null = null;
	let triggerControl: HTMLElement | null = null;
	let contentEl: HTMLElement | null = null;
	let previouslyFocused: HTMLElement | null = null;
	let shouldFocusContent = false;
	let positionFrame: number | undefined;
	let settleTimers: number[] = [];
	let resolvedMaxHeight = maxHeight ?? DEFAULT_MAX_HEIGHT;
	let lastContentHeight = 0;
	let heightConstrained = false;
	$: if (show) {
		resolvedMaxHeight = effectiveMaxHeight;
		schedulePositionUpdate();
	}

	/** Svelte action: moves the node to document.body and keeps it positioned as it resizes */
	function portal(node: HTMLElement) {
		document.body.appendChild(node);

		// Track scrollHeight as content grows; max-height clamping must not trigger a reposition loop.
		const resizeObserver = new ResizeObserver(() => {
			if (node.scrollHeight === lastContentHeight) return;
			lastContentHeight = node.scrollHeight;
			schedulePositionUpdate();
		});
		resizeObserver.observe(node);

		const triggerResizeObserver = new ResizeObserver(positionContent);
		if (triggerEl) triggerResizeObserver.observe(anchorElement ?? triggerEl);

		// Items can render after the menu opens, e.g. an async list.
		const mutationObserver = role === 'menu' ? new MutationObserver(markMenuItems) : null;
		mutationObserver?.observe(node, { childList: true, subtree: true });

		// Only an open menu listens on the window; long lists hold many closed ones.
		window.addEventListener('click', handleOutsideInteraction, true);
		window.addEventListener('dragstart', handleOutsideInteraction, true);
		window.addEventListener('keydown', handleKeydown);
		window.addEventListener('scroll', positionContent, true);
		window.addEventListener('resize', positionContent);

		return {
			destroy() {
				resizeObserver.disconnect();
				triggerResizeObserver.disconnect();
				mutationObserver?.disconnect();
				window.removeEventListener('click', handleOutsideInteraction, true);
				window.removeEventListener('dragstart', handleOutsideInteraction, true);
				window.removeEventListener('keydown', handleKeydown);
				window.removeEventListener('scroll', positionContent, true);
				window.removeEventListener('resize', positionContent);
				lastContentHeight = 0;
				if (node.parentNode) {
					node.parentNode.removeChild(node);
				}
			}
		};
	}

	/** Svelte action: captures the first child element as the trigger reference */
	function trigger(node: HTMLElement, expanded: boolean) {
		triggerEl = (node.firstElementChild as HTMLElement | null) || node;
		triggerControl = node.querySelector<HTMLElement>(
			'button, a[href], [tabindex]:not([tabindex="-1"])'
		);
		triggerControl?.setAttribute('aria-haspopup', role === 'dialog' ? 'dialog' : 'true');
		triggerControl?.setAttribute('aria-expanded', String(expanded));
		function handleClick(e: MouseEvent) {
			e.preventDefault();
			toggleOpen();
		}
		function handleKeydown(e: KeyboardEvent) {
			if (e.key === 'Enter' || e.key === ' ') {
				e.preventDefault();
				if (show) closeDropdown();
				else openDropdown(true);
			}
		}
		node.addEventListener('click', handleClick);
		node.addEventListener('keydown', handleKeydown);
		return {
			update(expanded: boolean) {
				triggerControl?.setAttribute('aria-expanded', String(expanded));
			},
			destroy() {
				node.removeEventListener('click', handleClick);
				node.removeEventListener('keydown', handleKeydown);
			}
		};
	}

	/**
	 * Height the content wants, independent of any max-height already applied here.
	 * Measuring offsetHeight alone would feed the previous clamp back into the next
	 * calculation, so the dropdown could flip between clamped and unclamped on every
	 * repositioning pass.
	 */
	function naturalContentHeight() {
		if (!contentEl) return 0;
		const previousMaxHeight = contentEl.style.maxHeight;
		contentEl.style.maxHeight = effectiveMaxHeight;
		const height = Math.max(contentEl.scrollHeight || 0, contentEl.getBoundingClientRect().height);
		contentEl.style.maxHeight = previousMaxHeight;
		return height;
	}

	function visualViewportRect() {
		const viewport = window.visualViewport;
		return {
			left: viewport?.offsetLeft ?? 0,
			top: viewport?.offsetTop ?? 0,
			width: viewport?.width ?? window.innerWidth,
			height: viewport?.height ?? window.innerHeight
		};
	}

	function positionContentDefault() {
		if (!triggerEl || !contentEl) return;
		const rect = (anchorElement ?? triggerEl).getBoundingClientRect();
		resolvedMaxHeight = effectiveMaxHeight;

		contentEl.style.position = 'fixed';
		contentEl.style.zIndex = `${zIndex}`;

		const contentHeight = naturalContentHeight();
		const spaceBelow = window.innerHeight - rect.bottom - sideOffset;
		const spaceAbove = rect.top - sideOffset;

		// Auto-flip: prefer the requested side, but flip if not enough space
		let openAbove = side === 'top';
		if (side === 'bottom' && spaceBelow < contentHeight && spaceAbove > spaceBelow) {
			openAbove = true;
		} else if (side === 'top' && spaceAbove < contentHeight && spaceBelow > spaceAbove) {
			openAbove = false;
		}

		const pane = (anchorElement ?? triggerEl)
			.closest('[data-panel-group]')
			?.getBoundingClientRect();
		if (pane) {
			const fitsAboveInPane = rect.top - Math.max(pane.top, 0) - sideOffset >= contentHeight;
			const fitsBelowInPane =
				Math.min(pane.bottom, window.innerHeight) - rect.bottom - sideOffset >= contentHeight;
			if (openAbove ? !fitsAboveInPane && fitsBelowInPane : !fitsBelowInPane && fitsAboveInPane) {
				openAbove = !openAbove;
			}
		}

		if (openAbove) {
			contentEl.style.bottom = `${window.innerHeight - rect.top + sideOffset}px`;
			contentEl.style.top = 'auto';
		} else {
			contentEl.style.top = `${rect.bottom + sideOffset}px`;
			contentEl.style.bottom = 'auto';
		}

		const availableHeight = Math.max(0, openAbove ? spaceAbove : spaceBelow);
		heightConstrained = contentHeight > availableHeight;
		if (heightConstrained) {
			resolvedMaxHeight = `min(${effectiveMaxHeight}, ${availableHeight}px)`;
		}

		const contentWidth = Math.max(
			contentEl.scrollWidth || 0,
			parseFloat(getComputedStyle(contentEl).width) || 0
		);

		if (align === 'center') {
			// Centered on the trigger, kept on screen.
			const left = rect.left + rect.width / 2 - contentWidth / 2;
			contentEl.style.left = `${Math.max(16, Math.min(left, window.innerWidth - contentWidth - 16))}px`;
			contentEl.style.right = 'auto';
		} else if ((align === 'end') !== (document.documentElement.dir === 'rtl')) {
			// `align` is logical: in RTL, start is the trigger's right edge.
			let right = window.innerWidth - rect.right;
			// Shift if overflowing left edge
			if (right + contentWidth > window.innerWidth) {
				right = window.innerWidth - contentWidth - 16;
			}
			contentEl.style.right = `${Math.max(16, right)}px`;
			contentEl.style.left = 'auto';
		} else {
			let left = rect.left;
			// Shift if overflowing right edge
			if (left + contentWidth + 16 > window.innerWidth) {
				left = window.innerWidth - contentWidth - 16;
			}
			contentEl.style.left = `${Math.max(16, left)}px`;
			contentEl.style.right = 'auto';
		}
	}

	function positionContentVisualViewport() {
		if (!triggerEl || !contentEl) return;
		const rect = (anchorElement ?? triggerEl).getBoundingClientRect();
		const viewport = visualViewportRect();
		const viewportRight = viewport.left + viewport.width;
		const viewportBottom = viewport.top + viewport.height;
		const pad = 8;

		contentEl.style.position = 'fixed';
		contentEl.style.zIndex = `${zIndex}`;

		const contentHeight = naturalContentHeight();
		const spaceBelow = viewportBottom - rect.bottom - sideOffset - pad;
		const spaceAbove = rect.top - viewport.top - sideOffset - pad;

		// Auto-flip: prefer the requested side, but flip if not enough space
		let openAbove = side === 'top';
		if (side === 'bottom' && spaceBelow < contentHeight && spaceAbove > spaceBelow) {
			openAbove = true;
		} else if (side === 'top' && spaceAbove < contentHeight && spaceBelow > spaceAbove) {
			openAbove = false;
		}

		const pane = (anchorElement ?? triggerEl)
			.closest('[data-panel-group]')
			?.getBoundingClientRect();
		if (pane) {
			const fitsAboveInPane =
				rect.top - Math.max(pane.top, viewport.top + pad) - sideOffset >= contentHeight;
			const fitsBelowInPane =
				Math.min(pane.bottom, viewportBottom - pad) - rect.bottom - sideOffset >= contentHeight;
			if (openAbove ? !fitsAboveInPane && fitsBelowInPane : !fitsBelowInPane && fitsAboveInPane) {
				openAbove = !openAbove;
			}
		}

		const availableHeight = Math.max(0, openAbove ? spaceAbove : spaceBelow);
		const constrainedHeight = contentHeight
			? Math.min(contentHeight, availableHeight)
			: contentHeight;
		const preferredTop = openAbove
			? rect.top - constrainedHeight - sideOffset
			: rect.bottom + sideOffset;
		const contentWidth = Math.max(
			contentEl.scrollWidth || 0,
			parseFloat(getComputedStyle(contentEl).width) || 0
		);
		const alignRight = (align === 'end') !== (document.documentElement.dir === 'rtl');
		const preferredLeft = alignRight && contentWidth ? rect.right - contentWidth : rect.left;
		const maxLeft = contentWidth ? viewportRight - contentWidth - pad : preferredLeft;

		const top = Math.max(
			viewport.top + pad,
			Math.min(preferredTop, viewportBottom - pad - constrainedHeight)
		);
		if (openAbove) {
			contentEl.style.bottom = `${window.innerHeight - top - constrainedHeight}px`;
			contentEl.style.top = 'auto';
		} else {
			contentEl.style.top = `${top}px`;
			contentEl.style.bottom = 'auto';
		}
		contentEl.style.left = `${Math.max(viewport.left + pad, Math.min(preferredLeft, maxLeft))}px`;
		contentEl.style.right = 'auto';
		heightConstrained = contentHeight > availableHeight;
		resolvedMaxHeight = heightConstrained
			? `min(${effectiveMaxHeight}, ${availableHeight}px)`
			: effectiveMaxHeight;
		contentEl.style.maxHeight = resolvedMaxHeight;
	}

	function positionContent() {
		if (!show) return;
		if (visualViewportAware) {
			positionContentVisualViewport();
		} else {
			positionContentDefault();
		}
	}

	function schedulePositionUpdate() {
		if (positionFrame != null) cancelAnimationFrame(positionFrame);
		positionFrame = requestAnimationFrame(() => {
			positionFrame = undefined;
			positionContent();
		});
	}

	function scheduleSettledPositionUpdates() {
		for (const timer of settleTimers) window.clearTimeout(timer);
		settleTimers = [];
		schedulePositionUpdate();
		for (const delay of [50, 150, 300]) {
			settleTimers.push(window.setTimeout(schedulePositionUpdate, delay));
		}
	}

	function markMenuItems() {
		contentEl
			?.querySelectorAll('button:not([role]), a[href]:not([role])')
			.forEach((item) => item.setAttribute('role', 'menuitem'));
	}

	async function afterOpen() {
		await tick();
		if (role === 'menu') markMenuItems();
		positionContent();

		// Re-check after transition renders real dimensions
		if (visualViewportAware) {
			scheduleSettledPositionUpdates();
		} else {
			setTimeout(positionContent, 50);
		}

		if (shouldFocusContent) {
			shouldFocusContent = false;
			const firstControl = contentEl?.querySelector<HTMLElement>(
				'button:not([disabled]), a[href], input'
			);
			const firstMenuItem =
				role === 'menu' && !firstControl?.matches('input')
					? contentEl?.querySelector<HTMLElement>('[role^="menuitem"]:not([disabled])')
					: null;
			(firstMenuItem ?? firstControl ?? contentEl)?.focus();
		}
	}

	function openDropdown(focusContent = false) {
		if (show) return;
		if (focusContent) {
			previouslyFocused =
				document.activeElement instanceof HTMLElement ? document.activeElement : null;
			shouldFocusContent = true;
		}
		show = true;
		onOpenChange(true);
	}

	export const openWithFocus = () => openDropdown(true);

	// Submenus can be portaled outside contentEl.
	function closeDropdown(
		restoreFocus = !!document.activeElement?.closest('[role="menu"], [data-dropdown]')
	) {
		if (!show) return;
		show = false;
		onOpenChange(false);
		shouldFocusContent = false;

		if (restoreFocus && previouslyFocused?.isConnected) {
			previouslyFocused.focus();
		}
		previouslyFocused = null;
	}

	function restoreFocusAfterClose() {
		if (contentEl?.contains(document.activeElement) && previouslyFocused?.isConnected) {
			previouslyFocused.focus();
		}
		previouslyFocused = null;
	}

	function toggleOpen() {
		if (show) {
			closeDropdown();
		} else {
			openDropdown(!$mobile);
		}
	}

	// React to external show changes (e.g. bind:show toggled by parent component)
	$: if (show) {
		afterOpen();
	} else {
		restoreFocusAfterClose();
	}

	function handleOutsideInteraction(event: MouseEvent) {
		const isClick = event.type === 'click';
		if (!show || !closeOnOutsideClick || (isClick && event.detail === 0)) return;
		if (!(event.target instanceof Node)) return;
		if (triggerEl?.contains(event.target)) return;
		if (contentEl?.contains(event.target)) return;
		// Submenus, listboxes and modals can be portaled outside contentEl.
		const portaled =
			event.target instanceof Element
				? event.target.closest(
						'[role="menu"], [role="listbox"], [aria-modal="true"], [data-dropdown]'
					)
				: null;
		if (portaled && !portaled.contains(triggerEl)) return;
		if (isClick) {
			event.preventDefault();
			event.stopPropagation();
		}
		closeDropdown(false);
	}

	function handleKeydown(event: KeyboardEvent) {
		if (event.isComposing || event.keyCode === 229) return;
		if (event.key === 'Escape' && show) {
			closeDropdown();
		}

		if (
			['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key) &&
			event.target instanceof HTMLElement &&
			event.target.matches('[role^="menuitem"]') &&
			contentEl?.contains(event.target)
		) {
			const items = [
				...contentEl.querySelectorAll<HTMLElement>('[role^="menuitem"]:not([disabled])')
			].filter((item) => item.getClientRects().length > 0);
			const index = items.indexOf(event.target);
			const nextIndex =
				event.key === 'Home'
					? 0
					: event.key === 'End'
						? items.length - 1
						: (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;

			event.preventDefault();
			items[nextIndex]?.focus();
		}
	}

	/** Close the dropdown programmatically */
	export function close() {
		closeDropdown();
	}

	import { onMount, onDestroy } from 'svelte';

	onMount(() => {
		if (visualViewportAware) {
			window.visualViewport?.addEventListener('resize', scheduleSettledPositionUpdates);
			window.visualViewport?.addEventListener('scroll', schedulePositionUpdate);
		}
	});
	onDestroy(() => {
		if (positionFrame != null) cancelAnimationFrame(positionFrame);
		for (const timer of settleTimers) window.clearTimeout(timer);
		if (visualViewportAware) {
			window.visualViewport?.removeEventListener('resize', scheduleSettledPositionUpdates);
			window.visualViewport?.removeEventListener('scroll', schedulePositionUpdate);
		}
	});
</script>

<span
	use:trigger={show}
	style="display: contents; cursor: pointer;"
	role={triggerControl ? undefined : 'button'}
	aria-haspopup={triggerControl ? undefined : role === 'dialog' ? 'dialog' : 'true'}
	aria-expanded={triggerControl ? undefined : show}
>
	<slot />
</span>

{#if show}
	<!-- svelte-ignore a11y-click-events-have-key-events -->
	<div
		use:portal
		bind:this={contentEl}
		data-dropdown
		class="no-drag-region {heightConstrained ? 'overflow-y-auto' : ''} {contentClass}"
		{role}
		aria-label={ariaLabel}
		tabindex="-1"
		style:max-height={resolvedMaxHeight}
		style:overflow-y="auto"
		transition:flyAndScale
		on:click={(e) => {
			e.stopPropagation();
			if (closeOnSelect && !e.defaultPrevented) closeDropdown();
		}}
		on:pointerdown={(e) => e.stopPropagation()}
		on:keydown={handleKeydown}
	>
		<slot name="content" />
	</div>
{/if}
