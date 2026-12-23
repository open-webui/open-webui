<script lang="ts">
	import { getContext, onDestroy } from 'svelte';
	import { NodeResizer, useSvelteFlow, type NodeProps } from '@xyflow/svelte';

	import type { CanvasNode, CanvasStroke } from '$lib/apis/canvases';
	import {
		colorValue,
		inkPath,
		inkWidth,
		scaleStrokes,
		strokeOutline,
		strokesOf,
		type CanvasContext
	} from './elements';
	import CanvasToolIcon from './CanvasToolIcon.svelte';

	type $$Props = NodeProps;
	export let id: $$Props['id'];
	export let data: $$Props['data'];
	export let selected: $$Props['selected'] = false;

	const canvas = getContext<CanvasContext>('canvas');
	const { reveals, revealed } = canvas;
	const { viewport } = useSvelteFlow();

	$: node = data.node as CanvasNode;
	$: width = inkWidth(node);
	$: color = colorValue(node.color) ?? 'currentColor';
	$: strokes = strokesOf(node);
	$: markerId = `canvas-ink-arrow-${id}`;
	// Lines and dashes are plain strokes; a pen's are filled outlines.
	$: plain = node.type === 'line' || node.dashed;

	// The strokes are drawn in their stored box and stretched to the node's, so they scale live as the corners
	// move; letting go stores the stretched points. The picture reaches past the box by the width of the pen.
	$: box = { width: Math.max(1, node.width ?? 1), height: Math.max(1, node.height ?? 1) };

	// A model's drawing appears as a hand would draw it. A curve of its path is 24 points, and takes as long as
	// the canvas's other motion, 200 ms.
	const POINTS_PER_MS = 24 / 200;
	let drawn = 0;
	let frame = 0;

	const reveal = () => {
		const start = performance.now();
		const step = (now: number) => {
			if ($reveals[0] !== id) return;
			drawn = Math.floor((now - start) * POINTS_PER_MS);
			if (drawn < strokes.reduce((sum, stroke) => sum + stroke.length, 0))
				frame = requestAnimationFrame(step);
			else revealed(id);
		};
		frame = requestAnimationFrame(step);
	};

	const firstPoints = (count: number): CanvasStroke[] => {
		const shown: CanvasStroke[] = [];
		for (const stroke of strokes) {
			if (count <= 0) break;
			shown.push(stroke.slice(0, count));
			count -= stroke.length;
		}
		return shown;
	};

	$: if ($reveals[0] === id && !frame) reveal();
	$: revealing = $reveals.includes(id);
	$: visible = revealing ? firstPoints(drawn) : strokes;
	$: tip = revealing ? visible.at(-1)?.at(-1) : undefined;

	onDestroy(() => {
		cancelAnimationFrame(frame);
		if ($reveals.includes(id)) revealed(id);
	});
</script>

<!-- The node's box only places it; strokes take the clicks, so ink never covers what lies under it. -->
<NodeResizer
	isVisible={selected && canvas.canEdit}
	onResizeEnd={(_, params) =>
		canvas.updateNode(id, {
			x: Math.round(params.x),
			y: Math.round(params.y),
			width: Math.round(params.width),
			height: Math.round(params.height),
			strokes: scaleStrokes(strokes, params.width / box.width, params.height / box.height),
			points: undefined,
			// Sized by hand, it no longer follows what it marked.
			on: undefined
		})}
/>

<svg
	class="absolute overflow-visible text-base-800 dark:text-base-200"
	style="pointer-events: none; left: {-width}px; top: {-width}px; width: calc(100% + {width *
		2}px); height: calc(100% + {width * 2}px);"
	viewBox="{-width} {-width} {box.width + width * 2} {box.height + width * 2}"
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
		d={visible.map(inkPath).join(' ')}
		fill="none"
		stroke="transparent"
		stroke-width={width + 10}
		stroke-linecap="round"
		stroke-linejoin="round"
		style="pointer-events: stroke;"
		vector-effect="non-scaling-stroke"
	/>
	<g opacity={node.tool === 'highlighter' ? 0.35 : selected ? 0.7 : 1}>
		{#each visible as stroke}
			{#if plain}
				<path
					d={inkPath(stroke)}
					fill="none"
					stroke={color}
					stroke-width={width}
					stroke-linecap="round"
					stroke-linejoin="round"
					stroke-dasharray={node.dashed ? `${width * 4} ${width * 3}` : undefined}
					marker-end={node.toEnd === 'arrow' ? `url(#${markerId})` : undefined}
					vector-effect="non-scaling-stroke"
				/>
			{:else}
				<path d={strokeOutline(stroke, width, node.tool)} fill={color} />
			{/if}
		{/each}
	</g>
	{#if selected}
		<path
			d={visible.map(inkPath).join(' ')}
			fill="none"
			stroke="currentColor"
			stroke-width={width + 4}
			stroke-linecap="round"
			opacity="0.15"
			vector-effect="non-scaling-stroke"
		/>
	{/if}
</svg>

{#if tip}
	<!-- The pen at work, its nib on the line and at one size whatever the zoom. -->
	<div
		class="pointer-events-none absolute origin-bottom-left text-base-500 dark:text-base-400"
		style="left: {Number(tip[0])}px; bottom: calc(100% - {Number(tip[1])}px); transform: scale({1 /
			$viewport.zoom});"
	>
		<CanvasToolIcon name="pen" className="size-4" />
	</div>
{/if}
