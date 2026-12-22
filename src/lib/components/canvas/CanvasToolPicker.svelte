<script lang="ts">
	import { settings } from '$lib/stores';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import CanvasToolIcon from './CanvasToolIcon.svelte';

	// One toolbar button for a family of tools: it uses the last one picked, and its chevron opens the rest.
	export let options: { id: string; label: string }[];
	export let value: string;
	export let active = false;
	export let columns = 5;
	export let label: string;
	export let onPick: (id: string) => void;

	export let buttonClass: string;
	export let idleClass: string;
	export let activeClass: string;

	let show = false;
	let group: HTMLDivElement;

	$: current = options.find((option) => option.id === value) ?? options[0];
</script>

<div class="flex items-center" bind:this={group}>
	<Tooltip content={current.label}>
		<button
			type="button"
			class="{buttonClass} {active ? activeClass : idleClass}"
			aria-label={current.label}
			aria-pressed={active}
			on:click={() => onPick(current.id)}
		>
			<CanvasToolIcon name={current.id} />
		</button>
	</Tooltip>
	<Dropdown bind:show side="top" align="center" anchorElement={group} sideOffset={8} closeOnSelect>
		<button
			type="button"
			class="inline-flex h-7 {($settings?.highContrastMode ?? false)
				? 'w-6'
				: 'w-3.5'} items-center justify-center rounded-md transition {idleClass}"
			aria-label={label}
		>
			<ChevronDown className="size-2.5" strokeWidth="2" />
		</button>
		<div
			slot="content"
			class="grid gap-0.5 rounded-xl border border-base-100 bg-base-0 p-1 dark:border-base-850 dark:bg-base-950"
			style="grid-template-columns: repeat({Math.min(columns, options.length)}, minmax(0, 1fr));"
		>
			{#each options as option (option.id)}
				<Tooltip content={option.label}>
					<button
						role="menuitemradio"
						aria-checked={option.id === value && active}
						type="button"
						class="{buttonClass} {option.id === value && active ? activeClass : idleClass}"
						aria-label={option.label}
						on:click={() => {
							onPick(option.id);
							show = false;
						}}
					>
						<CanvasToolIcon name={option.id} />
					</button>
				</Tooltip>
			{/each}
		</div>
	</Dropdown>
</div>
