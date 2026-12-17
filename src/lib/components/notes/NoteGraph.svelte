<script lang="ts">
	import { getContext, onDestroy, onMount } from 'svelte';
	import {
		forceCenter,
		forceCollide,
		forceLink,
		forceManyBody,
		forceSimulation,
		forceX,
		forceY,
		type Simulation,
		type SimulationLinkDatum,
		type SimulationNodeDatum
	} from 'd3-force';

	import type { NoteGraph } from '$lib/apis/notes';
	import type { NoteTarget } from './links';

	const i18n: any = getContext('i18n');

	export let graph: NoteGraph;
	export let showTags = false;
	export let showOrphans = true;
	export let showUnresolved = false;
	export let search = '';
	export let onOpen: (target: NoteTarget, event: MouseEvent) => void;

	type GraphNode = SimulationNodeDatum & {
		key: string;
		label: string;
		kind: 'note' | 'tag' | 'unresolved';
		degree: number;
	};
	type GraphLink = SimulationLinkDatum<GraphNode> & { kind: string };

	let canvas: HTMLCanvasElement;
	let container: HTMLDivElement;
	let width = 0;
	let height = 0;
	let nodes: GraphNode[] = [];
	let links: GraphLink[] = [];
	let simulation: Simulation<GraphNode, GraphLink> | null = null;
	let transform = { x: 0, y: 0, k: 1 };
	let hovered: GraphNode | null = null;

	/** One dot per note, as in Obsidian: pages are parts of a note, like Obsidian's headings. */
	const build = (
		graph: NoteGraph,
		showTags: boolean,
		showOrphans: boolean,
		showUnresolved: boolean
	) => {
		const byKey = new Map<string, GraphNode>();
		const edges = new Map<string, { source: string; target: string; kind: string }>();
		const connect = (source: string, target: string, kind: string) => {
			// Links between the same two notes, from any of their pages, draw as one line.
			const key = [source, target].sort().join('>');
			if (source !== target && !edges.has(key)) edges.set(key, { source, target, kind });
		};
		for (const note of graph.notes) {
			byKey.set(note.id, {
				key: note.id,
				label: note.title || 'Untitled',
				kind: 'note',
				degree: 0
			});
			if (showTags)
				for (const tag of note.tags) {
					const key = `tag:${tag}`;
					if (!byKey.has(key)) byKey.set(key, { key, label: `#${tag}`, kind: 'tag', degree: 0 });
					connect(note.id, key, 'tag');
				}
		}
		for (const link of graph.links) {
			let target = link.target_note_id;
			if (!byKey.has(target)) {
				if (!showUnresolved) continue;
				target = `unresolved:${target}`;
				if (!byKey.has(target))
					byKey.set(target, {
						key: target,
						label: $i18n.t('Unresolved'),
						kind: 'unresolved',
						degree: 0
					});
			}
			connect(link.source_note_id, target, link.kind);
		}
		const kept = [...edges.values()].filter(
			(edge) => byKey.has(edge.source) && byKey.has(edge.target)
		);
		for (const edge of kept) {
			byKey.get(edge.source)!.degree++;
			byKey.get(edge.target)!.degree++;
		}
		const previous = new Map(nodes.map((node) => [node.key, node]));
		nodes = [...byKey.values()]
			.filter((node) => showOrphans || node.degree > 0)
			.map((node) => {
				const old = previous.get(node.key);
				// Keep where a page was, but nothing left pinned or moving from an earlier layout.
				return old
					? Object.assign(old, { ...node, x: old.x, y: old.y, vx: 0, vy: 0, fx: null, fy: null })
					: node;
			});
		const present = new Set(nodes.map((node) => node.key));
		links = kept
			.filter((edge) => present.has(edge.source) && present.has(edge.target))
			.map((edge) => ({ ...edge }));

		simulation?.stop();
		simulation = forceSimulation(nodes)
			.force(
				'link',
				forceLink<GraphNode, GraphLink>(links).id((node) => node.key)
			)
			.force('charge', forceManyBody())
			.force('center', forceCenter(0, 0))
			// forceCenter only fixes the average position; without these, repulsion pushes unlinked
			// pages outward forever and the graph swells whenever the layout runs (e.g. while dragging).
			.force('x', forceX(0))
			.force('y', forceY(0))
			.force(
				'collide',
				forceCollide<GraphNode>((node) => radius(node) + 2)
			)
			.stop();
		// Lay out to rest before the first frame, so the graph never drifts or swells on open.
		// d3's own count of ticks for alpha to cool from 1 to alphaMin.
		const ticks = Math.ceil(
			Math.log(simulation.alphaMin()) / Math.log(1 - simulation.alphaDecay())
		);
		simulation.tick(ticks);
		simulation.on('tick', draw);
		fit();
	};

	const MIN_ZOOM = 0.1;
	const MAX_ZOOM = 8;
	// Set once you zoom, pan or drag; until then the graph keeps fitting its space as it resizes.
	let adjusted = false;

	/** Zooms so the whole cluster fills the space, with room for dots and labels at the edges. */
	function fit() {
		adjusted = false;
		if (!nodes.length || !width || !height) return;
		const xs = nodes.map((node) => node.x!);
		const ys = nodes.map((node) => node.y!);
		const [minX, maxX, minY, maxY] = [
			Math.min(...xs),
			Math.max(...xs),
			Math.min(...ys),
			Math.max(...ys)
		];
		// Screen-space padding: the largest dot and a label line, which keep their size at any zoom.
		const padding = Math.max(...nodes.map(radius)) + LABEL_SIZE * 2;
		const spans = [
			(width - padding * 2) / (maxX - minX),
			(height - padding * 2) / (maxY - minY)
		].filter((value) => Number.isFinite(value) && value > 0);
		const k = spans.length ? Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.min(...spans))) : 1;
		transform = { k, x: (-(minX + maxX) / 2) * k, y: (-(minY + maxY) / 2) * k };
		draw();
	}

	// Lay out again only when the data or a filter changes; hovering and panning must not reset the view.
	let builtGraph: NoteGraph | null = null;
	let builtKey = '';
	$: key = [showTags, showOrphans, showUnresolved].join('|');
	$: if (canvas && (graph !== builtGraph || key !== builtKey)) {
		builtGraph = graph;
		builtKey = key;
		build(graph, showTags, showOrphans, showUnresolved);
	}
	$: {
		search;
		hovered;
		draw();
	}

	const radius = (node: GraphNode) => 3 + Math.sqrt(node.degree) * 2;
	const LABEL_SIZE = 11;

	function draw() {
		const context = canvas?.getContext('2d');
		if (!context || !width) return;
		const ratio = window.devicePixelRatio || 1;
		context.setTransform(ratio, 0, 0, ratio, 0, 0);
		context.clearRect(0, 0, width, height);
		context.translate(width / 2 + transform.x, height / 2 + transform.y);
		context.scale(transform.k, transform.k);
		// Read the theme once per frame, not once per node.
		const style = getComputedStyle(container);
		const color = (name: string) => style.getPropertyValue(name).trim() || undefined;
		const text = color('--graph-text') ?? '#888';
		const line = color('--graph-line') ?? '#8884';
		const tag = color('--graph-tag') ?? text;
		const font = `${LABEL_SIZE / transform.k}px ${style.fontFamily}`;
		const match = search.trim().toLowerCase();
		const neighbours = new Set<string>();
		if (hovered)
			for (const link of links) {
				const s = (link.source as GraphNode).key;
				const t = (link.target as GraphNode).key;
				if (s === hovered.key) neighbours.add(t);
				if (t === hovered.key) neighbours.add(s);
			}

		for (const link of links) {
			const s = link.source as GraphNode;
			const t = link.target as GraphNode;
			const lit = hovered && (s === hovered || t === hovered);
			context.strokeStyle = lit ? text : line;
			context.setLineDash(link.kind === 'tag' ? [2, 2] : []);
			context.lineWidth = (lit ? 1.5 : 1) / transform.k;
			context.beginPath();
			context.moveTo(s.x!, s.y!);
			context.lineTo(t.x!, t.y!);
			context.stroke();
		}
		context.setLineDash([]);
		for (const node of nodes) {
			const dim =
				(match && !node.label.toLowerCase().includes(match)) ||
				(hovered && node !== hovered && !neighbours.has(node.key));
			context.globalAlpha = dim ? 0.25 : 1;
			context.fillStyle = node.kind === 'tag' ? tag : node.kind === 'unresolved' ? line : text;
			context.beginPath();
			context.arc(node.x!, node.y!, radius(node), 0, Math.PI * 2);
			context.fill();
			// Labels appear as you zoom in, and always for the hovered page and its neighbours.
			if (transform.k >= 1 || node === hovered || neighbours.has(node.key)) {
				context.fillStyle = text;
				context.font = font;
				context.textAlign = 'center';
				context.fillText(node.label, node.x!, node.y! + radius(node) + LABEL_SIZE / transform.k);
			}
		}
		context.globalAlpha = 1;
	}

	const toGraph = (event: MouseEvent) => {
		const rect = canvas.getBoundingClientRect();
		return {
			x: (event.clientX - rect.left - width / 2 - transform.x) / transform.k,
			y: (event.clientY - rect.top - height / 2 - transform.y) / transform.k
		};
	};
	const nodeAt = (event: MouseEvent) => {
		const point = toGraph(event);
		return nodes.find(
			(node) => Math.hypot(node.x! - point.x, node.y! - point.y) <= radius(node) + 2 / transform.k
		);
	};

	let dragging: GraphNode | null = null;
	let panning: { x: number; y: number } | null = null;
	let pressed: { x: number; y: number } | null = null;
	let moved = false;

	const pointerdown = (event: PointerEvent) => {
		if (event.button !== 0) return;
		canvas.setPointerCapture(event.pointerId);
		pressed = { x: event.clientX, y: event.clientY };
		moved = false;
		dragging = nodeAt(event) ?? null;
		if (!dragging) panning = { x: event.clientX - transform.x, y: event.clientY - transform.y };
		canvas.style.cursor = 'grabbing';
	};
	const pointermove = (event: PointerEvent) => {
		if (pressed && !moved) {
			// A press only becomes a drag once the pointer moves; a click must not disturb the layout.
			if (event.clientX === pressed.x && event.clientY === pressed.y) return;
			moved = true;
			adjusted = true;
			if (dragging) simulation?.alphaTarget(0.3).restart();
		}
		if (dragging) {
			const point = toGraph(event);
			dragging.fx = point.x;
			dragging.fy = point.y;
		} else if (panning) {
			transform = { ...transform, x: event.clientX - panning.x, y: event.clientY - panning.y };
			draw();
		} else {
			const node = nodeAt(event) ?? null;
			if (node !== hovered) hovered = node;
			canvas.style.cursor = node?.kind === 'note' ? 'pointer' : 'grab';
		}
	};
	const release = (event: PointerEvent, open: boolean) => {
		if (dragging) {
			if (moved) {
				dragging.fx = null;
				dragging.fy = null;
				simulation?.alphaTarget(0);
			} else if (open && dragging.kind === 'note') {
				onOpen({ noteId: dragging.key }, event);
			}
		}
		dragging = null;
		panning = null;
		pressed = null;
		canvas.style.cursor = 'grab';
	};
	const wheel = (event: WheelEvent) => {
		event.preventDefault();
		adjusted = true;
		// d3-zoom's wheel step: lines and pages scroll more per event than pixels, and a trackpad
		// pinch (sent with ctrlKey) is ten times finer than a wheel notch.
		const step =
			-event.deltaY *
			(event.deltaMode === 1 ? 0.05 : event.deltaMode ? 1 : 0.002) *
			(event.ctrlKey ? 10 : 1);
		const k = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, transform.k * Math.pow(2, step)));
		const rect = canvas.getBoundingClientRect();
		// Zoom about the pointer.
		const px = event.clientX - rect.left - width / 2;
		const py = event.clientY - rect.top - height / 2;
		transform = {
			k,
			x: px - ((px - transform.x) * k) / transform.k,
			y: py - ((py - transform.y) * k) / transform.k
		};
		draw();
	};

	let observer: ResizeObserver;
	onMount(() => {
		observer = new ResizeObserver(() => {
			const first = !width;
			width = container.clientWidth;
			height = container.clientHeight;
			const ratio = window.devicePixelRatio || 1;
			canvas.width = width * ratio;
			canvas.height = height * ratio;
			if (first || !adjusted) fit();
			else draw();
		});
		observer.observe(container);
	});
	onDestroy(() => {
		observer?.disconnect();
		simulation?.stop();
	});
</script>

<div
	bind:this={container}
	class="note-graph relative h-full w-full [--graph-line:color-mix(in_oklab,var(--color-base-500)_35%,transparent)] [--graph-tag:var(--color-base-400)] [--graph-text:var(--color-base-500)]"
>
	<canvas
		bind:this={canvas}
		class="absolute inset-0 size-full touch-none"
		aria-label={$i18n.t('Graph view')}
		role="img"
		on:pointerdown={pointerdown}
		on:pointermove={pointermove}
		on:pointerup={(event) => release(event, true)}
		on:pointercancel={(event) => release(event, false)}
		on:pointerleave={() => (hovered = null)}
		on:wheel={wheel}
		on:dblclick={fit}
	/>
	{#if !nodes.length}
		<div class="absolute inset-0 flex items-center justify-center text-xs text-base-500">
			{$i18n.t('No links yet')}
		</div>
	{/if}
</div>
