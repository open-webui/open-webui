<script context="module" lang="ts">
	// Open submenus are drawn in the body, so each one's trigger says which menu it belongs to.
	const openSubs = new Map<Element, { trigger: HTMLElement; close: () => void }>();

	/** Whether a menu holds this element, itself or in a submenu opened from it. */
	const holds = (menu: HTMLElement | null, target: EventTarget | null): boolean => {
		if (!menu || !(target instanceof Element)) return false;
		if (menu.contains(target)) return true;
		for (const [panel, { trigger }] of openSubs)
			if (panel !== menu && panel.contains(target)) return holds(menu, trigger);
		return false;
	};
</script>

<script lang="ts">
	import { flyAndScale } from '$lib/utils/transitions';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import { settings } from '$lib/stores';
	import { tick } from 'svelte';

	/** CSS classes for the sub-content container */
	export let contentClass =
		'select-none rounded-2xl p-1 z-50 bg-base-0 dark:bg-base-850 dark:text-base-0 shadow-lg border border-base-100 dark:border-base-800';

	/** Max width at the default 16px root size; scales with the interface. */
	export let maxWidth = 200;

	/** Side offset from the trigger in px (visual gap, bridged by invisible padding) */
	export let sideOffset = 8;

	export let role: 'menu' | 'dialog' = 'menu';
	export let ariaLabel: string | undefined = undefined;

	let open = false;
	let triggerEl: HTMLElement | null = null;
	let contentEl: HTMLElement | null = null;

	function trigger(node: HTMLElement, expanded: boolean) {
		triggerEl = (node.firstElementChild as HTMLElement | null) || node;
		triggerEl.setAttribute('aria-haspopup', role);
		triggerEl.setAttribute('aria-expanded', String(expanded));

		async function handleClick(event: MouseEvent) {
			event.preventDefault();
			await openSub(true);
		}

		async function handleKeydown(event: KeyboardEvent) {
			if (
				![
					'Enter',
					' ',
					document.documentElement.dir === 'rtl' ? 'ArrowLeft' : 'ArrowRight'
				].includes(event.key)
			)
				return;

			event.preventDefault();
			await openSub(true);
		}

		node.addEventListener('click', handleClick);
		node.addEventListener('keydown', handleKeydown);
		node.addEventListener('focusout', handleFocusOut);

		return {
			update(expanded: boolean) {
				triggerEl?.setAttribute('aria-expanded', String(expanded));
			},
			destroy() {
				node.removeEventListener('click', handleClick);
				node.removeEventListener('keydown', handleKeydown);
				node.removeEventListener('focusout', handleFocusOut);
			}
		};
	}

	function positionContent() {
		if (!triggerEl || !contentEl) return;
		const rect = triggerEl.getBoundingClientRect();

		contentEl.style.position = 'fixed';
		contentEl.style.zIndex = '99999';

		// Reset bridge padding
		contentEl.style.paddingLeft = '0';
		contentEl.style.paddingRight = '0';

		// Inherit min-width from parent dropdown container (apply to inner content)
		const innerContent = contentEl.firstElementChild as HTMLElement | null;
		const parentContainer = triggerEl.closest('[class*="rounded"]')?.parentElement;
		if (parentContainer && innerContent) {
			const parentWidth = parentContainer.offsetWidth;
			if (parentWidth > 0) {
				innerContent.style.minWidth = `min(${parentWidth}px, ${maxWidth / 16}rem)`;
			}
		}

		// Measure the inner content width for positioning decisions
		const contentWidth = innerContent?.offsetWidth || 200;
		const rightSpace = window.innerWidth - rect.right;

		// Submenus open toward the inline end: right in LTR, left in RTL when it fits.
		const fitsRight = rightSpace >= contentWidth + sideOffset;
		const fitsLeft = rect.left >= contentWidth + sideOffset;
		if (document.documentElement.dir === 'rtl' ? fitsRight && !fitsLeft : fitsRight) {
			// Open to the right: position flush with trigger, bridge gap with left padding
			contentEl.style.left = `${rect.right}px`;
			contentEl.style.right = 'auto';
			contentEl.style.paddingLeft = `${sideOffset}px`;
		} else {
			// Open to the left: position flush with trigger, bridge gap with right padding
			// Neither side fits on narrow screens: overlap the menu to stay on screen
			const right = Math.min(
				window.innerWidth - rect.left,
				window.innerWidth - contentWidth - sideOffset - 16
			);
			contentEl.style.right = `${right}px`;
			contentEl.style.left = 'auto';
			contentEl.style.paddingRight = `${sideOffset}px`;
		}

		// Vertical positioning with robust bounds clamping (shift method)
		const contentHeight = contentEl.offsetHeight || 0;
		let top = rect.top;

		// If it overflows the bottom edge
		if (top + contentHeight + 16 > window.innerHeight) {
			top = window.innerHeight - contentHeight - 16;
		}

		// If shifting it up causes it to overflow the top edge, cap it at 16px
		if (top < 16) {
			top = 16;
		}

		contentEl.style.top = `${top}px`;
	}

	function markMenuItems() {
		contentEl
			?.querySelectorAll('button:not([role]), a[href]:not([role])')
			.forEach((item) => item.closest('[role="menu"]') && item.setAttribute('role', 'menuitem'));
	}

	async function openSub(focus = false) {
		// One submenu of a menu at a time, also when a search in the other one holds it open.
		const menu = triggerEl?.closest('[role="menu"]');
		for (const { trigger, close } of [...openSubs.values()])
			if (trigger !== triggerEl && menu && trigger.closest('[role="menu"]') === menu) close();
		open = true;
		await tick();
		positionContent();
		// Re-position after transition starts rendering real dimensions
		setTimeout(positionContent, 50);

		markMenuItems();

		if (focus) {
			(
				contentEl?.querySelector<HTMLElement>('[role^="menuitem"]:not([disabled])') ?? contentEl
			)?.focus();
		}
	}

	async function handleMouseEnter() {
		await openSub();
	}

	const isTextField = (element: EventTarget | null) =>
		element instanceof HTMLElement && element.matches('input, textarea, [contenteditable="true"]');

	function handleContentKeydown(event: KeyboardEvent) {
		const closeKey = document.documentElement.dir === 'rtl' ? 'ArrowRight' : 'ArrowLeft';
		if ([closeKey, 'Home', 'End'].includes(event.key) && isTextField(event.target)) return;

		if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key) && contentEl) {
			const items = [
				...contentEl.querySelectorAll<HTMLElement>('[role^="menuitem"]:not([disabled])')
			].filter((item) => item.getClientRects().length > 0);
			const index = items.indexOf(event.target as HTMLElement);
			const nextIndex =
				event.key === 'Home'
					? 0
					: event.key === 'End'
						? items.length - 1
						: (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;

			event.preventDefault();
			event.stopPropagation();
			items[nextIndex]?.focus();
			return;
		}

		if (event.key !== 'Escape' && event.key !== closeKey) return;

		event.stopPropagation();
		open = false;
		triggerEl?.focus();
	}

	function handleFocusOut(event: FocusEvent) {
		const relatedTarget = event.relatedTarget as Node | null;

		if (!relatedTarget || !contentEl) return;
		if (holds(contentEl, relatedTarget) || triggerEl?.contains(relatedTarget)) return;
		open = false;
	}

	function handleMouseLeave(event: MouseEvent) {
		const relatedTarget = event.relatedTarget as Node | null;

		// Don't close if moving to the sub-content (including its bridge padding)
		if (holds(contentEl, relatedTarget)) return;
		if (relatedTarget && triggerEl?.contains(relatedTarget)) return;
		if (holds(contentEl, document.activeElement) && isTextField(document.activeElement)) return;
		open = false;
	}

	function handleContentMouseLeave(event: MouseEvent) {
		const relatedTarget = event.relatedTarget as Node | null;

		if (relatedTarget && triggerEl?.contains(relatedTarget)) return;
		if (holds(contentEl, relatedTarget)) return;
		if (holds(contentEl, document.activeElement) && isTextField(document.activeElement)) return;
		open = false;
	}

	function portal(node: HTMLElement) {
		document.body.appendChild(node);
		openSubs.set(node, { trigger: triggerEl!, close: () => (open = false) });

		const mutationObserver = new MutationObserver(markMenuItems);
		mutationObserver.observe(node, { childList: true, subtree: true });
		// What it lists may come later, or change while it is open.
		const resizeObserver = new ResizeObserver(() => requestAnimationFrame(positionContent));
		resizeObserver.observe(node);

		return {
			destroy() {
				openSubs.delete(node);
				mutationObserver.disconnect();
				resizeObserver.disconnect();
				if (node.parentNode) {
					node.parentNode.removeChild(node);
				}
			}
		};
	}
</script>

<svelte:window
	on:scroll|capture={() => requestAnimationFrame(positionContent)}
	on:resize={positionContent}
/>

<!-- svelte-ignore a11y-no-static-element-interactions -->
<div
	use:trigger={open}
	class="w-full {($settings?.highContrastMode ?? false)
		? '[&>button:hover]:bg-base-200! dark:[&>button:hover]:bg-base-800!'
		: '[&>button:hover]:bg-base-50/60 dark:[&>button:hover]:bg-base-800/60'}"
	on:mouseenter={handleMouseEnter}
	on:mouseleave={handleMouseLeave}
>
	<slot name="trigger" />
</div>

{#if open}
	<!-- svelte-ignore a11y-no-static-element-interactions -->
	<!-- Outer wrapper: positioned flush with trigger, invisible padding bridges the gap -->
	<div
		use:portal
		bind:this={contentEl}
		data-dropdown
		class="no-drag-region"
		{role}
		aria-label={ariaLabel}
		tabindex="-1"
		on:mouseleave={handleContentMouseLeave}
		on:keydown={handleContentKeydown}
		on:focusout={handleFocusOut}
	>
		<!-- Inner content: visual styles and transition -->
		<div transition:flyAndScale>
			<DropdownMenu className={contentClass} style="max-width: {maxWidth / 16}rem;">
				<slot />
			</DropdownMenu>
		</div>
	</div>
{/if}
