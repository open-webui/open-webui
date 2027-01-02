<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext } from 'svelte';
	import { Handle, NodeResizer, Position, type NodeProps } from '@xyflow/svelte';

	import type { CanvasNode } from '$lib/apis/canvases';
	import CanvasFileActions from './CanvasFileActions.svelte';
	import CanvasFileLink from './CanvasFileLink.svelte';
	import { colorValue, fileUrl, type CanvasContext } from './elements';

	type $$Props = NodeProps;
	export let id: $$Props['id'];
	export let data: $$Props['data'];
	export let selected: $$Props['selected'] = false;

	const i18n: typeof i18nType = getContext('i18n');
	const canvas = getContext<CanvasContext>('canvas');
	const { others, joined, snap } = canvas;

	let failed = false;

	$: node = data.node as CanvasNode;
	$: color = colorValue(node.color);
	$: file = node.file;
	$: src = fileUrl(file);
	$: if (file) failed = false;
	$: seenBy = $others[id] ?? [];
</script>

<NodeResizer
	isVisible={selected && canvas.canEdit}
	keepAspectRatio
	onResizeEnd={(_, params) =>
		canvas.updateNode(id, {
			x: Math.round(params.x),
			y: Math.round(params.y),
			width: Math.round(params.width),
			height: Math.round(params.height)
		})}
/>

<div
	class="group/file relative size-full {$joined.has(id) ? 'canvas-joined' : ''} {$snap?.nodeId ===
	id
		? 'canvas-snap'
		: ''}"
	style={seenBy.length ? `outline: 2px solid ${seenBy[0].color}; outline-offset: 3px;` : ''}
>
	{#if failed || !src}
		<div
			class="flex size-full items-center justify-center rounded-lg border border-base-300 text-[0.8125rem] text-base-400 dark:border-base-700"
		>
			{$i18n.t('Not available')}
		</div>
	{:else}
		<img
			{src}
			alt={node.label ?? ''}
			draggable="false"
			class="size-full rounded-lg {color ? 'border' : ''}"
			style={color ? `border-color: ${color};` : ''}
			on:error={() => (failed = true)}
		/>
	{/if}

	{#if node.source}
		<div
			class="absolute bottom-full left-0 mb-1 max-w-full truncate text-[0.6875rem] text-base-500"
		>
			<CanvasFileLink source={node.source} />{node.label ?? ''}
		</div>
	{/if}
	{#if src}
		<div
			class="absolute top-2 right-2 flex gap-1 opacity-0 transition group-hover/file:opacity-100 focus-within:opacity-100"
		>
			<CanvasFileActions {node} />
		</div>
	{/if}

	{#if seenBy.length}
		<div
			class="pointer-events-none absolute -top-5 left-0 rounded px-1 text-[0.625rem] whitespace-nowrap text-white"
			style="background: {seenBy[0].color};"
		>
			{seenBy.map((other) => other.name).join(', ')}
		</div>
	{/if}

	{#each [Position.Top, Position.Right, Position.Bottom, Position.Left] as position}
		<Handle
			type="source"
			{position}
			id={position}
			isConnectable={canvas.canEdit}
			class="canvas-handle {$snap?.nodeId === id && $snap.side === position
				? 'canvas-snap-side'
				: ''}"
		/>
	{/each}
</div>
