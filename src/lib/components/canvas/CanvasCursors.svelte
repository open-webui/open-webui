<script lang="ts">
	import { useSvelteFlow } from '@xyflow/svelte';

	import { colorOf } from './elements';
	import type { CanvasPerson } from './session';

	export let people: CanvasPerson[];
	export let cursors: Record<string, { x: number; y: number }>;

	const { viewport } = useSvelteFlow();
</script>

<!-- The others' pointers, kept at one size whatever the zoom. -->
<div class="pointer-events-none absolute inset-0 z-10 overflow-hidden" aria-hidden="true">
	{#each people.filter((person) => cursors[person.id]) as person (person.id)}
		{@const { x, y } = cursors[person.id]}
		<div
			class="absolute top-0 left-0"
			style="color: {colorOf(person.id)}; transform: translate({x * $viewport.zoom +
				$viewport.x}px, {y * $viewport.zoom + $viewport.y}px);"
		>
			<svg class="size-4" viewBox="0 0 16 16" fill="currentColor">
				<path d="M0 0 L5 14 L7.5 7.5 L14 5 Z" />
			</svg>
			<div
				class="ms-3 w-max rounded px-1 text-[0.625rem] text-white"
				style="background: {colorOf(person.id)};"
			>
				{person.name}
			</div>
		</div>
	{/each}
</div>
