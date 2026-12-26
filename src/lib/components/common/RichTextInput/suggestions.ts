import { createClassComponent } from 'svelte/legacy';

import tippy, { type Instance } from 'tippy.js';

export function getSuggestionRenderer(Component: any, ComponentProps: any = {}) {
	return function suggestionRenderer() {
		let component = null;
		let container: HTMLDivElement | null = null;

		let popup: Instance | null = null;
		let resizeObserver: ResizeObserver | null = null;
		let refEl: HTMLDivElement | null = null; // dummy reference

		return {
			onStart: (props: any) => {
				container = document.createElement('div');
				container.className = 'suggestion-list-container';
				document.body.appendChild(container);

				// mount Svelte component
				component = createClassComponent({
					component: Component,
					target: container,
					props: {
						char: props?.text?.charAt(0),
						query: props?.query,
						command: (item) => {
							props.command(item);
						},
						...ComponentProps
					},
					context: new Map<string, any>([
						['i18n', ComponentProps?.i18n],
						...(ComponentProps?.chat ? [['chat', ComponentProps.chat] as [string, any]] : [])
					])
				});

				// Create a tiny reference element so outside taps are truly "outside"
				refEl = document.createElement('div');
				Object.assign(refEl.style, {
					position: 'fixed',
					left: '0px',
					top: '0px',
					width: '0px',
					height: '0px'
				});
				document.body.appendChild(refEl);

				popup = tippy(refEl, {
					getReferenceClientRect: props.clientRect as any,
					appendTo: () => document.body,
					content: container,
					interactive: true,
					trigger: 'manual',
					theme: 'transparent',
					maxWidth: 'none',
					placement: 'top-start',
					offset: [-10, -2],
					arrow: false,
					popperOptions: {
						strategy: 'fixed',
						modifiers: [
							{
								name: 'preventOverflow',
								options: {
									rootBoundary: 'viewport', // keep within the viewport
									altAxis: true, // also prevent overflow on the cross axis (X)
									tether: true,
									padding: 8
								}
							},
							{
								name: 'flip',
								options: {
									rootBoundary: 'viewport',
									fallbackPlacements: ['bottom-start'],
									altAxis: false,
									padding: 8
								}
							},
							// Ensure transforms don’t cause layout widening in some browsers
							{ name: 'computeStyles', options: { adaptive: true } }
						]
					},
					// Helps avoid accidental focus/hover “linking” from far away elements
					interactiveBorder: 8
				});
				// Async suggestions can change the menu size after its initial placement.
				resizeObserver = new ResizeObserver(() => popup?.popperInstance?.update());
				resizeObserver.observe(container);
				popup?.show();
			},

			onUpdate: (props: any) => {
				if (!component) return;

				component.$set({
					query: props.query,
					command: (item) => {
						props.command(item);
					}
				});

				if (props.clientRect && popup) {
					popup.setProps({ getReferenceClientRect: props.clientRect as any });
				}
			},

			onKeyDown: (props: any) => {
				// forward to the Svelte component’s handler
				// (expose this from component as `export function onKeyDown(evt)`)
				// @ts-ignore
				return component?._onKeyDown?.(props.event) ?? false;
			},

			onExit: () => {
				resizeObserver?.disconnect();
				resizeObserver = null;
				popup?.destroy();
				popup = null;

				try {
					component?.$destroy();
				} catch (e) {
					console.error('Error unmounting component:', e);
				}

				component = null;

				if (container?.parentNode) container.parentNode.removeChild(container);
				container = null;

				if (refEl?.parentNode) refEl.parentNode.removeChild(refEl);
				refEl = null;
			}
		};
	};
}
