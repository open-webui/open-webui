<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext } from 'svelte';
	import { NodeResizer, type NodeProps } from '@xyflow/svelte';

	import type { CanvasNode } from '$lib/apis/canvases';
	import { colorValue, focusWhenVisible, type CanvasContext } from './elements';

	type $$Props = NodeProps;
	export let id: $$Props['id'];
	export let data: $$Props['data'];
	export let selected: $$Props['selected'] = false;

	const i18n: typeof i18nType = getContext('i18n');
	const canvas = getContext<CanvasContext>('canvas');
	const { editing, snap } = canvas;

	let input: HTMLInputElement;
	let draft = '';
	let started = false;

	$: node = data.node as CanvasNode;
	$: color = colorValue(node.color);

	$: if ($editing === id && !started) begin();
	$: if ($editing !== id) started = false;

	const begin = () => {
		started = true;
		draft = node.label ?? '';
	};

	const commit = () => {
		if ($editing !== id) return;
		editing.set(null);
		if (draft !== (node.label ?? '')) canvas.updateNode(id, { label: draft });
	};
</script>

<NodeResizer
	isVisible={selected && canvas.canEdit}
	onResizeEnd={(_, params) =>
		canvas.updateNode(id, {
			x: Math.round(params.x),
			y: Math.round(params.y),
			width: Math.round(params.width),
			height: Math.round(params.height)
		})}
/>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	class="relative size-full rounded-xl border border-base-300 dark:border-base-700 {$snap?.nodeId ===
	id
		? 'canvas-snap'
		: ''}"
	style={color ? `background: ${color}0d; border-color: ${color};` : ''}
	on:dblclick|stopPropagation={() => canvas.canEdit && editing.set(id)}
>
	<!-- The border and title take clicks; the inside lets them through to what the group holds. -->
	<svg class="absolute inset-0 size-full overflow-visible" aria-hidden="true">
		<rect
			width="100%"
			height="100%"
			rx="12"
			fill="none"
			stroke="transparent"
			stroke-width="12"
			style="pointer-events: stroke;"
		/>
	</svg>
	<div
		class="absolute -top-6 left-1 text-[0.8125rem] whitespace-nowrap text-base-600 dark:text-base-300"
		style="pointer-events: auto;"
	>
		{#if $editing === id}
			<input
				bind:this={input}
				use:focusWhenVisible
				bind:value={draft}
				aria-label={$i18n.t('Name')}
				class="nodrag bg-transparent outline-hidden"
				on:blur={commit}
				on:keydown={(e) => {
					if (e.key === 'Enter') input.blur();
					if (e.key === 'Escape') {
						draft = node.label ?? '';
						input.blur();
					}
				}}
			/>
		{:else}
			{node.label || ' '}
		{/if}
	</div>
</div>
