<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext } from 'svelte';
	import { Handle, NodeResizer, Position, type NodeProps } from '@xyflow/svelte';

	import type { CanvasNode } from '$lib/apis/canvases';
	import {
		COLORS,
		OUTLINES,
		SEQUENCE_ROW,
		colorValue,
		focusWhenVisible,
		type CanvasContext
	} from './elements';
	import CanvasToolIcon from './CanvasToolIcon.svelte';

	type $$Props = NodeProps;
	export let id: $$Props['id'];
	export let data: $$Props['data'];
	export let selected: $$Props['selected'] = false;

	const i18n: typeof i18nType = getContext('i18n');
	const canvas = getContext<CanvasContext>('canvas');
	const { refs, others, editing, joined, snap } = canvas;

	let input: HTMLTextAreaElement;
	let draft = '';
	let started = false;
	// While the corners are dragged the box follows them; otherwise its stored size is its smallest.
	let resizing = false;

	$: node = data.node as CanvasNode;
	$: shape = node.type === 'ref' ? 'rectangle' : (node.shape ?? 'rectangle');
	$: color = colorValue(node.color);
	$: ref = node.type === 'ref' ? $refs[id] : null;
	$: seenBy = $others[id] ?? [];
	$: sizeStyle =
		!resizing && shape !== 'lifeline' && node.width && node.height
			? `min-width: ${Number(node.width)}px; min-height: ${Number(node.height)}px;`
			: '';
	$: refLabels = {
		task: $i18n.t('Task'),
		note: $i18n.t('Note'),
		chat: $i18n.t('Chat'),
		user: $i18n.t('User')
	} as Record<string, string>;

	// The editor starts editing a node it just made; a double-click starts it here.
	$: if ($editing === id && !started) begin();
	$: if ($editing !== id) started = false;

	const begin = () => {
		started = true;
		draft = node.text ?? '';
	};

	const startEditing = () => {
		if (canvas.canEdit && node.type !== 'ref') editing.set(id);
	};

	const commit = () => {
		if ($editing !== id) return;
		editing.set(null);
		if (draft !== (node.text ?? '')) canvas.updateNode(id, { text: draft });
	};

	const onKeydown = (e: KeyboardEvent) => {
		if (e.key === 'Enter' && !e.shiftKey) {
			e.preventDefault();
			input.blur();
		}
		if (e.key === 'Escape') {
			draft = node.text ?? '';
			input.blur();
		}
	};

	// Room around the text, so it sits inside each outline.
	const PADDING: Record<string, string> = {
		none: 'px-1',
		rectangle: 'rounded-lg px-3 py-1.5',
		pill: 'rounded-full px-5 py-1.5',
		ellipse: 'rounded-[50%] px-6 py-3',
		sticky: 'min-h-24 min-w-24 rounded-md px-3 py-2',
		diamond: 'px-10 py-6',
		hexagon: 'px-7 py-3',
		parallelogram: 'px-8 py-2',
		cylinder: 'px-4 pt-6 pb-4',
		speech: 'px-4 pt-2 pb-7',
		cloud: 'px-9 pt-7 pb-5',
		person: 'flex-col gap-1'
	};

	// Color goes on the border and as a light tint, never a solid fill.
	$: tint = shape === 'sticky' ? (color ?? COLORS['3']) : color;
	$: frame = tint
		? `background: ${tint}${shape === 'sticky' ? '2e' : '14'}; border-color: ${tint};`
		: '';
</script>

<NodeResizer
	isVisible={selected && canvas.canEdit && $editing !== id}
	onResizeStart={() => (resizing = true)}
	onResizeEnd={(_, params) => {
		resizing = false;
		canvas.updateNode(id, {
			x: Math.round(params.x),
			y: Math.round(params.y),
			width: Math.round(params.width),
			height: Math.round(params.height)
		});
	}}
/>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	class="relative h-full text-[0.8125rem] {$joined.has(id)
		? 'canvas-joined'
		: ''} {$snap?.nodeId === id ? 'canvas-snap' : ''} leading-5 text-base-900 dark:text-base-100"
	style={seenBy.length ? `outline: 2px solid ${seenBy[0].color}; outline-offset: 3px;` : ''}
	on:dblclick|stopPropagation={startEditing}
>
	{#if shape === 'lifeline'}
		<div class="flex h-full flex-col items-center">
			<div
				style:pointer-events="auto"
				class="flex w-full shrink-0 items-center justify-center rounded-lg border border-base-300 bg-base-0 px-3 text-center whitespace-pre dark:border-base-700 dark:bg-base-950
					"
				style="height: {SEQUENCE_ROW}px; {frame}"
			>
				{#if $editing === id}
					<textarea
						bind:this={input}
						use:focusWhenVisible
						bind:value={draft}
						aria-label={$i18n.t('Text')}
						rows="1"
						class="nodrag w-full resize-none bg-transparent text-center outline-hidden"
						on:blur={commit}
						on:keydown={onKeydown}
					></textarea>
				{:else}
					{node.text || ' '}
				{/if}
			</div>
			<div
				class="w-px flex-1 border-l border-dashed border-base-400 dark:border-base-600"
				style="pointer-events: auto;"
			></div>
		</div>
	{:else}
		<div
			class="relative flex size-full min-h-9 min-w-16 items-center justify-center text-center whitespace-pre {PADDING[
				shape
			] ?? ''}
				{shape in OUTLINES || shape === 'person' || shape === 'none'
				? ''
				: 'border border-base-300 bg-base-0 dark:border-base-700 dark:bg-base-950'}
				"
			style="{sizeStyle} {shape in OUTLINES || shape === 'person' || shape === 'none' ? '' : frame}"
		>
			{#if shape in OUTLINES}
				<svg
					class="absolute inset-0 -z-10 size-full overflow-visible"
					viewBox="0 0 100 100"
					preserveAspectRatio="none"
					aria-hidden="true"
				>
					<path
						d={OUTLINES[shape]}
						vector-effect="non-scaling-stroke"
						class="fill-base-0 stroke-base-300 dark:fill-base-950 dark:stroke-base-700"
						style={color ? `fill: ${color}14; stroke: ${color};` : ''}
						stroke-width="1"
					/>
				</svg>
			{:else if shape === 'person'}
				<div class="flex flex-col items-center gap-1" style={color ? `color: ${color};` : ''}>
					<CanvasToolIcon name="person" className="size-8" />
				</div>
			{/if}

			{#if $editing === id}
				<textarea
					bind:this={input}
					use:focusWhenVisible
					bind:value={draft}
					aria-label={$i18n.t('Text')}
					rows={Math.max(1, draft.split('\n').length)}
					cols={Math.max(4, ...draft.split('\n').map((line) => line.length))}
					class="nodrag resize-none bg-transparent text-center outline-hidden"
					on:blur={commit}
					on:keydown={onKeydown}
				></textarea>
			{:else if node.type === 'ref'}
				<div class="flex flex-col items-start text-start">
					<div class="text-[0.6875rem] text-base-500">
						{refLabels[node.ref?.type ?? ''] ?? ''}{ref?.number ? ` #${ref.number}` : ''}
					</div>
					{#if !ref}
						<div class="text-base-400">…</div>
					{:else if ref.unavailable}
						<div class="text-base-400">{$i18n.t('Not available')}</div>
					{:else}
						<a
							href={ref.href}
							class="nodrag hover:underline"
							on:click|preventDefault={() => ref?.href && canvas.open(ref.href)}>{ref.title}</a
						>
						{#if ref.status || ref.assignee}
							<div class="text-[0.6875rem] text-base-500">
								{[ref.status, ref.assignee].filter(Boolean).join(' · ')}
							</div>
						{/if}
					{/if}
				</div>
			{:else}
				{node.text || ' '}
			{/if}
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
