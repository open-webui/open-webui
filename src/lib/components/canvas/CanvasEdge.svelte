<script lang="ts">
	import { getContext } from 'svelte';
	import {
		BaseEdge,
		EdgeLabelRenderer,
		Position,
		getBezierPath,
		getSmoothStepPath,
		useSvelteFlow,
		type EdgeProps
	} from '@xyflow/svelte';

	import type i18nType from '$lib/i18n';
	import type { CanvasEdge } from '$lib/apis/canvases';
	import GarbageBin from '$lib/components/icons/GarbageBin.svelte';
	import { SEQUENCE_ROW, focusWhenVisible, type CanvasContext } from './elements';

	type $$Props = EdgeProps;
	export let id: $$Props['id'];
	export let type: $$Props['type'] = 'canvas';
	export let source: $$Props['source'];
	export let target: $$Props['target'];
	export let sourceX: $$Props['sourceX'];
	export let sourceY: $$Props['sourceY'];
	export let targetX: $$Props['targetX'];
	export let targetY: $$Props['targetY'];
	export let sourcePosition: $$Props['sourcePosition'];
	export let targetPosition: $$Props['targetPosition'];
	export let markerStart: $$Props['markerStart'] = undefined;
	export let markerEnd: $$Props['markerEnd'] = undefined;
	export let data: $$Props['data'] = {};
	export let selected: $$Props['selected'] = false;

	const i18n: typeof i18nType = getContext('i18n');
	const canvas = getContext<CanvasContext>('canvas');
	const { editing, hoveredEdge } = canvas;
	const flow = useSvelteFlow();
	const { viewport } = flow;

	let input: HTMLInputElement;
	let draft = '';
	let started = false;

	$: edge = data?.edge as CanvasEdge;
	$: message = type === 'message';

	// A message runs across the lifelines on its own row, below the header row; one to itself loops out and back.
	$: row = sourceY + SEQUENCE_ROW * ((edge?.order ?? 0) + 1) + SEQUENCE_ROW / 2;
	$: selfLoop = message && sourceX === targetX;

	// The elbow's middle segment runs across when both ends leave from the top or bottom, and up and down when
	// both leave from the sides; a bend is where it sits, as a share of the way from the start to the end.
	const vertical = (position: Position) =>
		position === Position.Top || position === Position.Bottom;
	$: middle = message
		? null
		: vertical(sourcePosition) && vertical(targetPosition)
			? 'across'
			: !vertical(sourcePosition) && !vertical(targetPosition)
				? 'upright'
				: null;
	$: bend = bendDrag ?? edge?.bend ?? 0.5;
	$: centerY = middle === 'across' ? sourceY + (targetY - sourceY) * bend : undefined;
	$: centerX = middle === 'upright' ? sourceX + (targetX - sourceX) * bend : undefined;

	// Dragging an end: the arrow follows the pointer until it lands on a box.
	let endDrag: { end: 'from' | 'to'; x: number; y: number } | null = null;
	let bendDrag: number | null = null;

	// The route the layout found, while both boxes are still where they were routed, even mid-drag.
	$: route = (() => {
		void [sourceX, sourceY, targetX, targetY];
		const saved = data?.route as CanvasEdge['route'];
		if (message || !saved) return null;
		const key = (at: ReturnType<typeof box>) =>
			at ? [at.x, at.y, at.width, at.height].map((value) => Math.round(value)).join() : '';
		return key(box(source)) === saved.from.join() && key(box(target)) === saved.to.join()
			? saved
			: null;
	})();

	// Through a route's points with the corners rounded: straight halfway to each turn, curving through it.
	const throughPoints = (points: [number, number][]) => {
		const [first, ...rest] = points;
		const last = rest.pop()!;
		let d = `M${first[0]} ${first[1]}`;
		rest.forEach(([x, y], index) => {
			const [nx, ny] = rest[index + 1] ?? last;
			d += ` Q${x} ${y} ${(x + nx) / 2} ${(y + ny) / 2}`;
		});
		return `${d} L${last[0]} ${last[1]}`;
	};

	// Boxes that overlap across the arrow's way get a straight arrow through the middle of the overlap, not an
	// elbow with a small jog; a bend someone set keeps its elbow.
	const box = (nodeId: string) => {
		const node = flow.getInternalNode(nodeId);
		const at = node?.internals.positionAbsolute;
		const { width, height } = node?.measured ?? {};
		return at && width && height ? { x: at.x, y: at.y, width, height } : null;
	};
	$: straight = (() => {
		// Positions change as the boxes move, so this runs again then.
		void [sourceX, sourceY, targetX, targetY];
		if (message || route || edge?.bend !== undefined) return null;
		const from = box(source);
		const to = box(target);
		if (!from || !to) return null;
		const down =
			sourcePosition === Position.Bottom && targetPosition === Position.Top && targetY > sourceY;
		const up =
			sourcePosition === Position.Top && targetPosition === Position.Bottom && targetY < sourceY;
		const right =
			sourcePosition === Position.Right && targetPosition === Position.Left && targetX > sourceX;
		const left =
			sourcePosition === Position.Left && targetPosition === Position.Right && targetX < sourceX;
		if (down || up) {
			const low = Math.max(from.x, to.x);
			const high = Math.min(from.x + from.width, to.x + to.width);
			if (low > high) return null;
			const x = (low + high) / 2;
			return { from: { x, y: sourceY }, to: { x, y: targetY } };
		}
		if (right || left) {
			const low = Math.max(from.y, to.y);
			const high = Math.min(from.y + from.height, to.y + to.height);
			if (low > high) return null;
			const y = (low + high) / 2;
			return { from: { x: sourceX, y }, to: { x: targetX, y } };
		}
		return null;
	})();

	$: start = message
		? { x: sourceX, y: row }
		: route
			? { x: route.points[0][0], y: route.points[0][1] }
			: (straight?.from ?? { x: sourceX, y: sourceY });
	$: finish = message
		? { x: targetX, y: row }
		: route
			? { x: route.points[route.points.length - 1][0], y: route.points[route.points.length - 1][1] }
			: (straight?.to ?? { x: targetX, y: targetY });

	$: [path, labelX, labelY] = endDrag
		? [
				endDrag.end === 'from'
					? `M${endDrag.x} ${endDrag.y} L${finish.x} ${finish.y}`
					: `M${start.x} ${start.y} L${endDrag.x} ${endDrag.y}`,
				(start.x + finish.x) / 2,
				(start.y + finish.y) / 2
			]
		: route
			? [
					throughPoints(route.points),
					...(route.label ?? route.points[Math.floor(route.points.length / 2)])
				]
			: message
				? selfLoop
					? [
							`M${sourceX} ${row} h${SEQUENCE_ROW} v${SEQUENCE_ROW / 2} h-${SEQUENCE_ROW}`,
							sourceX + SEQUENCE_ROW,
							row - SEQUENCE_ROW / 4
						]
					: [
							`M${sourceX} ${row} L${targetX} ${row}`,
							(sourceX + targetX) / 2,
							row - SEQUENCE_ROW / 4
						]
				: straight
					? [
							`M${straight.from.x} ${straight.from.y} L${straight.to.x} ${straight.to.y}`,
							(straight.from.x + straight.to.x) / 2,
							(straight.from.y + straight.to.y) / 2
						]
					: // Someone bent it with the pill: an elbow at that bend. Otherwise a smooth curve, the same
						// look as a routed arrow, so moving a box doesn't turn a curve into corners.
						edge?.bend !== undefined || bendDrag !== null
						? getSmoothStepPath({
								sourceX,
								sourceY,
								targetX,
								targetY,
								sourcePosition,
								targetPosition,
								borderRadius: 8,
								centerX,
								centerY
							})
						: getBezierPath({
								sourceX,
								sourceY,
								targetX,
								targetY,
								sourcePosition,
								targetPosition
							});

	$: style = [
		`stroke: ${endDrag || bendDrag !== null || selected ? 'var(--canvas-selection)' : (data?.color ?? 'var(--canvas-edge, #9ca3af)')}`,
		`stroke-width: ${selected ? 2 : 1.5}`,
		edge?.dashed ? 'stroke-dasharray: 6 4' : ''
	]
		.filter(Boolean)
		.join('; ');

	const toFlow = (event: PointerEvent) =>
		flow.screenToFlowPosition({ x: event.clientX, y: event.clientY });

	const startEndDrag = (event: PointerEvent, end: 'from' | 'to') => {
		event.stopPropagation();
		(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
		endDrag = { end, ...toFlow(event) };
	};

	// Dropped on a box, the end attaches to the side the snap preview showed; anywhere else, it stays free.
	const finishEndDrag = (event: PointerEvent) => {
		if (!endDrag) return;
		const end = endDrag.end;
		endDrag = null;
		const other = end === 'from' ? edge.toNode : edge.fromNode;
		const at = toFlow(event);
		const target = canvas.snapAt(at, [other]);
		canvas.snap.set(null);
		canvas.moveEnd(id, end, target ? { nodeId: target.nodeId, side: target.side } : at);
	};

	const startBendDrag = (event: PointerEvent) => {
		event.stopPropagation();
		(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
		bendDrag = bend;
	};

	const moveBend = (event: PointerEvent) => {
		if (bendDrag === null) return;
		const point = toFlow(event);
		const across = middle === 'across';
		const span = across ? targetY - sourceY : targetX - sourceX;
		if (span) bendDrag = (across ? point.y - sourceY : point.x - sourceX) / span;
	};

	const finishBend = () => {
		if (bendDrag === null) return;
		const value = Math.round(bendDrag * 1000) / 1000;
		bendDrag = null;
		canvas.updateEdge(id, { bend: value === 0.5 ? undefined : value });
	};

	$: if ($editing === id && !started) begin();
	$: if ($editing !== id) started = false;

	const begin = () => {
		started = true;
		draft = edge?.label ?? '';
	};

	const commit = () => {
		if ($editing !== id) return;
		editing.set(null);
		if (draft !== (edge?.label ?? '')) canvas.updateEdge(id, { label: draft || undefined });
	};

	$: dragging = !!endDrag || bendDrag !== null;
	$: showHandles = canvas.canEdit && (selected || dragging || $hoveredEdge === id);
	// Hovering the end dots keeps them up after the pointer leaves the line itself.
	let overHandles = false;
	$: if (overHandles) hoveredEdge.set(id);
	$: bendPoint =
		straight || route
			? null
			: middle === 'across'
				? { x: (sourceX + targetX) / 2, y: sourceY + (targetY - sourceY) * bend }
				: middle === 'upright'
					? { x: sourceX + (targetX - sourceX) * bend, y: (sourceY + targetY) / 2 }
					: null;
</script>

<!-- An arrow takes clicks as far out as a box's edge would, whatever the zoom. -->
<BaseEdge {id} {path} {markerStart} {markerEnd} {style} interactionWidth={24 / $viewport.zoom} />

{#if edge?.label || $editing === id}
	<EdgeLabelRenderer>
		<div
			data-canvas-edge-label={id}
			class="nodrag nopan absolute rounded bg-base-0/90 px-1 text-[0.75rem] leading-4 whitespace-pre text-base-700 dark:bg-base-950/90 dark:text-base-300"
			style="transform: translate(-50%, -50%) translate({labelX}px, {labelY}px); pointer-events: all;"
		>
			{#if $editing === id}
				<input
					bind:this={input}
					use:focusWhenVisible
					bind:value={draft}
					aria-label={$i18n.t('Text')}
					size={Math.max(4, draft.length)}
					class="bg-transparent outline-hidden"
					on:blur={commit}
					on:keydown={(e) => {
						if (e.key === 'Enter') input.blur();
						if (e.key === 'Escape') {
							draft = edge?.label ?? '';
							input.blur();
						}
					}}
				/>
			{:else}
				{edge.label}
			{/if}
		</div>
	</EdgeLabelRenderer>
{/if}

{#if showHandles}
	<EdgeLabelRenderer>
		{#each [{ end: 'from', point: endDrag?.end === 'from' ? endDrag : start }, { end: 'to', point: endDrag?.end === 'to' ? endDrag : finish }] as handle (handle.end)}
			<!-- svelte-ignore a11y_no_static_element_interactions -->
			<div
				class="canvas-edge-end nodrag nopan absolute size-3 cursor-grab rounded-full"
				style="transform: translate(-50%, -50%) translate({handle.point.x}px, {handle.point
					.y}px); pointer-events: all;"
				on:pointerdown={(event) => startEndDrag(event, handle.end as 'from' | 'to')}
				on:pointermove={(event) => {
					if (endDrag?.end !== handle.end) return;
					// Over a box, the end jumps to the side it would attach to, and the box shows it.
					const at = toFlow(event);
					const target = canvas.snapAt(at, [handle.end === 'from' ? edge.toNode : edge.fromNode]);
					canvas.snap.set(target);
					endDrag = { end: handle.end, ...(target?.point ?? at) };
				}}
				on:pointerup={finishEndDrag}
				on:pointercancel={() => {
					endDrag = null;
					canvas.snap.set(null);
				}}
				on:pointerenter={() => (overHandles = true)}
				on:pointerleave={() => (overHandles = false)}
			></div>
		{/each}

		{#if selected && !dragging}
			<!-- Selected, an arrow can be removed here as well as with Delete. -->
			<div
				class="nodrag nopan absolute flex items-center rounded-lg border border-base-100 bg-base-0 p-0.5 dark:border-base-850 dark:bg-base-950"
				style="transform: translate(-50%, calc(-100% - {SEQUENCE_ROW /
					2}px)) translate({labelX}px, {labelY}px); pointer-events: all;"
			>
				<button
					type="button"
					class="inline-flex size-6 items-center justify-center rounded-md text-base-500 transition hover:bg-base-100 hover:text-base-900 dark:text-base-400 dark:hover:bg-base-800 dark:hover:text-base-0"
					aria-label={$i18n.t('Delete')}
					title={$i18n.t('Delete')}
					on:pointerdown|stopPropagation
					on:click={() => canvas.removeIds([id])}
				>
					<GarbageBin className="size-3.5" />
				</button>
			</div>
		{/if}

		{#if bendPoint && !endDrag}
			<!-- svelte-ignore a11y_no_static_element_interactions -->
			<div
				class="canvas-edge-bend nodrag nopan absolute rounded-full
					{middle === 'across' ? 'h-1.5 w-4 cursor-ns-resize' : 'h-4 w-1.5 cursor-ew-resize'}"
				style="transform: translate(-50%, -50%) translate({bendPoint.x}px, {bendPoint.y}px); pointer-events: all;"
				on:pointerdown={startBendDrag}
				on:pointermove={moveBend}
				on:pointerup={finishBend}
				on:pointercancel={() => (bendDrag = null)}
			></div>
		{/if}
	</EdgeLabelRenderer>
{/if}
