<script lang="ts">
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';

	type Item = { title: string; detail?: string; group?: string };

	export let query = '';
	export let command: (item: any) => void;
	/** Items for the query typed after the trigger; called again as it changes. */
	export let load: (query: string) => Item[] | Promise<Item[]>;

	let items: Item[] = [];
	let selectedIndex = 0;
	let request = 0;

	$: refresh(query);
	const refresh = async (query: string) => {
		const current = ++request;
		const loaded = await load(query);
		if (current !== request) return;
		items = loaded;
		selectedIndex = 0;
	};

	// Called by the suggestion renderer.
	export function _onKeyDown(event: KeyboardEvent) {
		if (!items.length) return false;
		if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
			selectedIndex =
				(selectedIndex + (event.key === 'ArrowUp' ? -1 : 1) + items.length) % items.length;
			document
				.querySelector('.note-suggestions [data-selected="true"]')
				?.scrollIntoView({ block: 'nearest' });
			return true;
		}
		if (event.key === 'Enter' || event.key === 'Tab') {
			event.preventDefault();
			command(items[selectedIndex]);
			return true;
		}
		// Escape falls through to the suggestion plugin, which closes the list.
		return false;
	}
</script>

{#if items.length}
	<div class="note-suggestions" id="suggestions-container">
		<DropdownMenu className="w-80 max-w-[calc(100vw-1rem)] overflow-x-hidden font-sans text-xs">
			<div class="overflow-y-auto overflow-x-hidden scrollbar-thin max-h-60">
				{#each items as item, i}
					{#if item.group && item.group !== items[i - 1]?.group}
						<div class="app-muted mb-0.5 px-2 pt-1 pb-0.5 text-[0.625rem] leading-none">
							{item.group}
						</div>
					{/if}
					<button
						type="button"
						on:click={() => command(item)}
						on:mousemove={() => (selectedIndex = i)}
						class="flex h-6 w-full items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] transition-colors duration-75 hover:bg-base-50/40 dark:hover:bg-base-800/40 {i ===
						selectedIndex
							? 'app-interactive-active'
							: ''}"
						data-selected={i === selectedIndex}
					>
						<div class="min-w-0 flex-1 truncate">{item.title}</div>
						{#if item.detail}
							<div class="app-muted max-w-32 shrink-0 truncate text-[0.625rem]">{item.detail}</div>
						{/if}
					</button>
				{/each}
			</div>
		</DropdownMenu>
	</div>
{/if}
