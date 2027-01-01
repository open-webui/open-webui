<script lang="ts">
	import DOMPurify from 'dompurify';

	import { onDestroy, tick } from 'svelte';

	import { settings } from '$lib/stores';

	import tippy, {
		type Instance as TippyInstance,
		type Placement as TippyPlacement,
		type Props as TippyProps
	} from 'tippy.js';

	export let elementId = '';

	export let as = 'div';
	export let className = 'flex';

	export let placement: TippyPlacement = 'top';
	export let content = `I'm a tooltip!`;
	export let touch = true;
	export let theme = '';
	export let offset: TippyProps['offset'] = [0, 4];
	export let allowHTML = false;
	export let tippyOptions: Partial<TippyProps> = {};
	export let interactive = false;

	export let onClick = () => {};

	let tooltipElement: HTMLElement | null = null;
	let tooltipInstance: TippyInstance | null = null;
	// tippy is costly to set up, so it waits for the first hover or focus.
	// elementId content would show in the page until tippy takes it.
	let activated = !!elementId;

	function destroyInstance() {
		if (tooltipInstance) {
			tooltipInstance.destroy();
			tooltipInstance = null;
		}
	}

	$: interactiveProps = interactive
		? { interactive: true, aria: { expanded: false } }
		: ($settings?.highContrastMode ?? false)
			? {
					interactive: true,
					appendTo: () => document.body,
					aria: { expanded: false, content: 'describedby' }
				}
			: { interactive: false };

	$: tooltipInstance?.setProps(interactiveProps);

	$: if (activated && tooltipElement && (content || elementId)) {
		let tooltipContent: string | Element | DocumentFragment | null = null;

		if (elementId) {
			tooltipContent = document.getElementById(elementId);
		} else {
			tooltipContent = allowHTML
				? DOMPurify.sanitize(content, { FORBID_TAGS: ['style', 'form'], FORBID_ATTR: ['style'] })
				: content;
		}

		// After the element changes, the old instance must be destroyed, otherwise the detached tippy floating DOM will be left behind
		if (tooltipInstance && tooltipInstance.reference !== tooltipElement) {
			destroyInstance();
		}

		if (tooltipInstance) {
			tooltipInstance.setContent(tooltipContent ?? '');
		} else {
			if (content) {
				tooltipInstance = tippy(tooltipElement, {
					content: tooltipContent ?? '',
					placement,
					allowHTML,
					touch,
					trigger: 'mouseenter focusin',
					onShow: () => {
						const focused = document.activeElement;
						if (
							!tooltipElement?.matches(':hover') &&
							tooltipElement?.contains(focused) &&
							!focused?.matches(':focus-visible')
						) {
							return false;
						}
					},
					...(theme !== '' ? { theme } : { theme: 'dark' }),
					arrow: false,
					offset,
					...interactiveProps,
					plugins: [
						{
							fn: (instance) => {
								const onKeyDown = (e: KeyboardEvent) => {
									if (e.key === 'Escape') {
										if (!tooltipElement?.querySelector('[aria-haspopup][aria-expanded="true"]')) {
											e.stopPropagation();
										}
										instance.hide();
									}
								};

								return {
									onMount: () => document.addEventListener('keydown', onKeyDown),
									onHide: () => document.removeEventListener('keydown', onKeyDown),
									onDestroy: () => document.removeEventListener('keydown', onKeyDown)
								};
							}
						}
					],
					...tippyOptions
				});
			}
		}
	} else if (tooltipInstance && content === '') {
		destroyInstance();
	}

	onDestroy(() => {
		destroyInstance();
	});
</script>

<!-- svelte-ignore a11y-no-static-element-interactions -->
<svelte:element
	this={as}
	bind:this={tooltipElement}
	class={className}
	on:click={(e) => {
		// A tap leaves the tooltip up beside the menu it opened.
		if ((e.target as Element).closest('[aria-haspopup]')) tooltipInstance?.hide();
		onClick();
	}}
	on:pointerenter={() => (activated = true)}
	on:focusin={async () => {
		if (activated) return;
		activated = true;
		await tick();
		tooltipInstance?.show();
	}}
>
	<slot />
</svelte:element>

<slot name="tooltip"></slot>
