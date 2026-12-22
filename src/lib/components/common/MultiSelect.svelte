<script lang="ts">
	import { tick, createEventDispatcher } from 'svelte';
	import { flyAndScale } from '$lib/utils/transitions';
	import { mobile } from '$lib/stores';

	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';

	const dispatch = createEventDispatcher();

	export let value: string[] = [];
	export let options: ({ label?: string; value: string } | string)[] = [];
	export let placeholder = '';
	export let className = '';
	export let ariaLabel = '';

	let open = false;
	let triggerEl;
	let contentEl;

	$: items = options.map((option) =>
		typeof option === 'object' && option !== null
			? { value: option.value, label: option.label ?? option.value }
			: { value: option, label: option }
	);

	$: selectedValues = Array.isArray(value) ? value : [];
	$: selectedLabels = items
		.filter((item) => selectedValues.includes(item.value))
		.map((item) => item.label);

	const toggleItem = (itemValue) => {
		const current = Array.isArray(value) ? value : [];
		value = current.includes(itemValue)
			? current.filter((v) => v !== itemValue)
			: [...current, itemValue];
		dispatch('change');
	};

	/** Svelte action: moves the node to document.body (portal) */
	function portal(node) {
		document.body.appendChild(node);
		return {
			destroy() {
				if (node.parentNode) {
					node.parentNode.removeChild(node);
				}
			}
		};
	}

	function positionContent() {
		if (!triggerEl || !contentEl) return;
		const rect = triggerEl.getBoundingClientRect();

		contentEl.style.position = 'fixed';
		contentEl.style.zIndex = '9999';
		contentEl.style.top = `${rect.bottom + 4}px`;
		contentEl.style.left = `${rect.left}px`;
		contentEl.style.minWidth = `${rect.width}px`;
	}

	async function toggleOpen(focusContent = false) {
		open = !open;
		if (open) {
			await tick();
			positionContent();
			if (focusContent) {
				contentEl?.querySelector<HTMLElement>('button')?.focus();
			}
		}
	}

	function handleTriggerKeydown(event) {
		if (event.target === triggerEl && (event.key === 'Enter' || event.key === ' ')) {
			event.preventDefault();
			toggleOpen(true);
		}
	}

	function handleWindowClick(event) {
		if (!open) return;
		if (triggerEl?.contains(event.target)) return;
		if (contentEl?.contains(event.target)) return;
		open = false;
	}

	function handleKeydown(event) {
		if (event.key === 'Escape' && open) {
			const restoreFocus = contentEl?.contains(document.activeElement);
			open = false;
			if (restoreFocus) triggerEl?.focus();
		}
	}
</script>

<svelte:window
	on:click={handleWindowClick}
	on:dragstart|capture={handleWindowClick}
	on:keydown={handleKeydown}
	on:scroll|capture={positionContent}
	on:resize={positionContent}
/>

<button
	bind:this={triggerEl}
	class="focus-ring {className}"
	aria-label={`${ariaLabel}: ${selectedLabels.length ? selectedLabels.join(', ') : placeholder}`}
	type="button"
	aria-expanded={open}
	on:click={() => toggleOpen(!$mobile)}
	on:keydown={handleTriggerKeydown}
>
	<div class="flex w-full items-center justify-between gap-2">
		<span class="truncate text-start {selectedLabels.length ? '' : 'text-base-500'}">
			{selectedLabels.length ? selectedLabels.join(', ') : placeholder}
		</span>

		<ChevronDown className="size-3 shrink-0" strokeWidth="2.5" />
	</div>
</button>

{#if open}
	<div use:portal bind:this={contentEl} transition:flyAndScale>
		<div
			class="rounded-2xl min-w-[10.625rem] max-h-72 overflow-y-auto p-1 border border-base-100 dark:border-base-800 bg-base-0 dark:bg-base-850 dark:text-base-0 shadow-lg"
			role="listbox"
			aria-multiselectable="true"
			aria-label={ariaLabel}
		>
			{#each items as item}
				<button
					class="focus-ring flex w-full gap-2 items-center px-3 py-1.5 text-sm cursor-pointer hover:bg-base-50 dark:hover:bg-base-800 rounded-xl"
					type="button"
					role="option"
					aria-selected={selectedValues.includes(item.value)}
					on:click={() => toggleItem(item.value)}
				>
					<div
						class="size-3.5 shrink-0 rounded-sm flex items-center justify-center outline -outline-offset-1 outline-[1.5px] {selectedValues.includes(
							item.value
						)
							? 'bg-base-1000 outline-base-1000 text-base-0'
							: 'outline-base-200 dark:outline-base-600'}"
					>
						{#if selectedValues.includes(item.value)}
							<svg
								class="size-3"
								aria-hidden="true"
								xmlns="http://www.w3.org/2000/svg"
								fill="none"
								viewBox="0 0 24 24"
							>
								<path
									stroke="currentColor"
									stroke-linecap="round"
									stroke-linejoin="round"
									stroke-width="3"
									d="m5 12 4.7 4.5 9.3-9"
								/>
							</svg>
						{/if}
					</div>

					<span
						class="truncate {selectedValues.includes(item.value)
							? ''
							: 'text-base-500 dark:text-base-400'}"
					>
						{item.label}
					</span>
				</button>
			{/each}
		</div>
	</div>
{/if}
