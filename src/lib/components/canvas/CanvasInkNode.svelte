<script lang="ts">
	import { getContext } from 'svelte';
	import { NodeResizer, type NodeProps } from '@xyflow/svelte';

	import type { CanvasNode } from '$lib/apis/canvases';
	import { COLORS, INK_WIDTH, inkPath, type CanvasContext } from './elements';

	type $$Props = NodeProps;
	export let id: $$Props['id'];
	export let data: $$Props['data'];
	export let selected: $$Props['selected'] = false;

	$: node = data.node as CanvasNode;
	$: width = INK_WIDTH[node.tool ?? 'pen'];
	$: color = node.color ? COLORS[node.color] : 'currentColor';
	$: path = inkPath(node.points ?? []);
	$: markerId = `canvas-ink-arrow-${id}`;

	const canvas = getContext<CanvasContext>('canvas');

	// The stroke is drawn in its stored box and stretched to the node's, so it scales live as the corners move;
	// letting go stores the stretched points.
	$: box = { width: Math.max(1, node.width ?? 1), height: Math.max(1, node.height ?? 1) };
</script>

<!-- The node's box only places it; strokes take the clicks, so ink never covers what lies under it. -->
<NodeResizer
	isVisible={selected && canvas.canEdit}
	onResizeEnd={(_, params) => {
		const sx = params.width / box.width;
		const sy = params.height / box.height;
		canvas.updateNode(id, {
			x: Math.round(params.x),
			y: Math.round(params.y),
			width: Math.round(params.width),
			height: Math.round(params.height),
			points: (node.points ?? []).map(
				([x, y]) => [Math.round(x * sx), Math.round(y * sy)] as [number, number]
			)
		});
	}}
/>

<svg
	class="size-full overflow-visible text-base-800 dark:text-base-200"
	style="pointer-events: none;"
	viewBox="0 0 {box.width} {box.height}"
	preserveAspectRatio="none"
	aria-hidden="true"
>
	{#if node.toEnd === 'arrow'}
		<defs>
			<marker
				id={markerId}
				viewBox="0 0 10 10"
				refX="8"
				refY="5"
				markerWidth="6"
				markerHeight="6"
				orient="auto-start-reverse"
			>
				<path d="M 0 0 L 10 5 L 0 10 z" fill={color} />
			</marker>
		</defs>
	{/if}
	<path
		d={path}
		fill="none"
		stroke="transparent"
		stroke-width={width + 10}
		stroke-linecap="round"
		stroke-linejoin="round"
		style="pointer-events: stroke;"
		vector-effect="non-scaling-stroke"
	/>
	<path
		d={path}
		fill="none"
		stroke={color}
		stroke-width={width}
		stroke-linecap="round"
		stroke-linejoin="round"
		stroke-dasharray={node.dashed ? `${width * 4} ${width * 3}` : undefined}
		opacity={node.tool === 'highlighter' ? 0.35 : selected ? 0.7 : 1}
		marker-end={node.toEnd === 'arrow' ? `url(#${markerId})` : undefined}
		vector-effect="non-scaling-stroke"
	/>
	{#if selected}
		<path
			d={path}
			fill="none"
			stroke="currentColor"
			stroke-width={width + 4}
			stroke-linecap="round"
			opacity="0.15"
			vector-effect="non-scaling-stroke"
		/>
	{/if}
</svg>
