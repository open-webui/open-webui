import type { Edge, Node } from '@xyflow/svelte';
import { MarkerType } from '@xyflow/svelte';

import type { Readable, Writable } from 'svelte/store';

import type { CanvasEdge, CanvasNode, CanvasRefState } from '$lib/apis/canvases';

export type Snap = {
	nodeId: string;
	side: 'top' | 'right' | 'bottom' | 'left';
	point: { x: number; y: number };
};

// What the board gives its nodes and edges.
export type CanvasContext = {
	canEdit: boolean;
	refs: Readable<Record<string, CanvasRefState>>;
	// Who else has each element selected.
	others: Readable<Record<string, { name: string; color: string }[]>>;
	// The element whose text is being edited.
	editing: Writable<string | null>;
	// The arrow under the pointer, which shows its end dots without being selected first.
	hoveredEdge: Writable<string | null>;
	// The innermost box containing a canvas point, if any.
	boxAt: (at: { x: number; y: number }, exclude?: string[]) => string | null;
	// Where a dragged arrow end would attach: the box under it and that box's nearest side, with the
	// side's dot as the point to draw to. `snap` holds it while dragging, for the box to show.
	snapAt: (at: { x: number; y: number }, exclude?: string[]) => Snap | null;
	snap: Writable<Snap | null>;
	// Boxes joined by a selected arrow, which show their side dots.
	joined: Readable<Set<string>>;
	removeIds: (ids: string[]) => void;
	// Moves an arrow's end onto a box, or to a free point on the canvas.
	moveEnd: (
		edgeId: string,
		end: 'from' | 'to',
		to: { nodeId: string; side?: CanvasEdge['fromSide'] } | { x: number; y: number }
	) => void;
	updateNode: (id: string, changes: Partial<CanvasNode>) => void;
	updateEdge: (id: string, changes: Partial<CanvasEdge>) => void;
	open: (href: string) => void;
};

type Side = 'top' | 'right' | 'bottom' | 'left';

// The JSON Canvas preset colors, in its order: red, orange, yellow, green, cyan, purple.
export const COLORS: Record<string, string> = {
	'1': '#fb464c',
	'2': '#e9973f',
	'3': '#e0de71',
	'4': '#44cf6e',
	'5': '#53dfdd',
	'6': '#a882ff'
};

export const newId = () => crypto.randomUUID().replaceAll('-', '').slice(0, 8);

// A sequence diagram's row: one message per row under the lifeline header, the header's own height.
export const SEQUENCE_ROW = 40;

// A new sticky or shape's smallest size (min-w-24 min-h-24 and min-w-16 min-h-9 in CanvasShapeNode),
// so a click can center it before it is measured.
export const placedSize = (tool: string) =>
	tool === 'sticky' ? { width: 96, height: 96 } : { width: 64, height: 36 };

// The flow keeps a new node invisible until it has measured it, and an invisible field can't take focus:
// try each frame until it does, or until the field is gone.
export const focusWhenVisible = (field: HTMLInputElement | HTMLTextAreaElement) => {
	let frame = requestAnimationFrame(function attempt() {
		if (!field.isConnected) return;
		field.focus({ preventScroll: true });
		if (document.activeElement === field) field.select();
		else frame = requestAnimationFrame(attempt);
	});
	return { destroy: () => cancelAnimationFrame(frame) };
};

// Shapes CSS can't draw are outlines in a 100 by 100 box, stretched to fit the text.
export const OUTLINES: Record<string, string> = {
	diamond: 'M50 0 L100 50 L50 100 L0 50 Z',
	hexagon: 'M18 0 H82 L100 50 L82 100 H18 L0 50 Z',
	parallelogram: 'M15 0 H100 L85 100 H0 Z',
	cylinder: 'M0 12 A50 12 0 0 1 100 12 V88 A50 12 0 0 1 0 88 Z M0 12 A50 12 0 0 0 100 12',
	speech:
		'M6 0 H94 A6 6 0 0 1 100 6 V70 A6 6 0 0 1 94 76 H36 L20 100 L24 76 H6 A6 6 0 0 1 0 70 V6 A6 6 0 0 1 6 0 Z',
	cloud:
		'M26 92 C10 92 0 80 3 66 C5 55 14 49 24 51 C22 33 38 20 54 25 C62 9 86 11 90 31 C102 34 104 54 95 63 C103 76 92 92 78 92 Z'
};

export const isInk = (node: CanvasNode) => node.type === 'drawing' || node.type === 'line';

const center = (node: CanvasNode) => ({
	x: (node.x ?? 0) + (node.width ?? 0) / 2,
	y: (node.y ?? 0) + (node.height ?? 0) / 2
});

// Without a side, an arrow leaves and enters on the sides facing each other.
const facingSides = (from: CanvasNode, to: CanvasNode): [Side, Side] => {
	const a = center(from);
	const b = center(to);
	const dx = b.x - a.x;
	const dy = b.y - a.y;
	if (Math.abs(dx) > Math.abs(dy)) return dx > 0 ? ['right', 'left'] : ['left', 'right'];
	return dy > 0 ? ['bottom', 'top'] : ['top', 'bottom'];
};

export const toFlowNode = (id: string, node: CanvasNode, previous?: Node): Node => {
	const type =
		node.type === 'group'
			? 'group'
			: node.type === 'point'
				? 'point'
				: isInk(node)
					? 'ink'
					: 'shape';
	const sized = type !== 'shape' || node.shape === 'lifeline';
	return {
		id,
		type,
		position:
			previous?.dragging && previous.position
				? previous.position
				: { x: node.x ?? 0, y: node.y ?? 0 },
		data: { node },
		selected: previous?.selected ?? false,
		// Unplaced nodes are measured where they are, out of sight, until the layout places them.
		hidden: false,
		// Boxes sit above arrows: ink, groups and lifelines only take clicks on what they draw, so the
		// arrows under them stay clickable.
		style: node.layout
			? 'opacity: 0; pointer-events: none;'
			: type === 'ink' || type === 'group' || type === 'point' || node.shape === 'lifeline'
				? 'pointer-events: none;'
				: undefined,
		...(sized && node.width && node.height ? { width: node.width, height: node.height } : {}),
		// A point's x and y are its center.
		...(type === 'point' ? { origin: [0.5, 0.5] as [number, number] } : {}),
		// Groups sit under what they hold; free arrow ends sit over everything, to be grabbed.
		zIndex: type === 'group' ? -1 : type === 'ink' ? 1 : type === 'point' ? 2 : 0
	};
};

export const toFlowEdge = (
	id: string,
	edge: CanvasEdge,
	nodes: Record<string, CanvasNode>,
	previous?: Edge
): Edge | null => {
	const from = nodes[edge.fromNode];
	const to = nodes[edge.toNode];
	if (!from || !to) return null;
	const message = edge.order !== undefined;
	const [fromSide, toSide] = message
		? (['top', 'top'] as [Side, Side])
		: [edge.fromSide, edge.toSide].every(Boolean)
			? [edge.fromSide as Side, edge.toSide as Side]
			: facingSides(from, to);
	const color = edge.color ? COLORS[edge.color] : undefined;
	const marker = (end?: string) =>
		end === 'arrow' ? { type: MarkerType.ArrowClosed, color, width: 16, height: 16 } : undefined;
	return {
		id,
		type: message ? 'message' : 'canvas',
		source: edge.fromNode,
		target: edge.toNode,
		sourceHandle: edge.fromSide ?? fromSide,
		targetHandle: edge.toSide ?? toSide,
		selected: previous?.selected ?? false,
		label: edge.label,
		markerStart: marker(edge.fromEnd),
		// JSON Canvas: an edge ends in an arrow unless it says otherwise.
		markerEnd: marker(edge.toEnd ?? 'arrow'),
		data: { edge, color }
	};
};

// Layout for nodes the model added without a place: measured sizes in, positions out.

type Box = { x: number; y: number; width: number; height: number };

export const layoutNodes = (
	nodes: Record<string, CanvasNode>,
	edges: Record<string, CanvasEdge>,
	sizes: Record<string, { width: number; height: number }>
): Record<string, Partial<CanvasNode>> | null => {
	const pending = Object.entries(nodes).filter(([, node]) => node.layout);
	if (!pending.length) return null;
	// Wait until every node to place has been measured.
	if (pending.some(([id, node]) => node.type !== 'group' && !sizes[id])) return null;

	const placed = Object.values(nodes).filter(
		(node) => !node.layout && node.x !== undefined && node.y !== undefined
	);
	const right = placed.length
		? Math.max(...placed.map((node) => (node.x ?? 0) + (node.width ?? 0)))
		: 0;
	const top = placed.length ? Math.min(...placed.map((node) => node.y ?? 0)) : 0;

	const batches = new Map<string, [string, CanvasNode][]>();
	for (const entry of pending) {
		const batch = entry[1].layout!.batch;
		batches.set(batch, [...(batches.get(batch) ?? []), entry]);
	}

	const changes: Record<string, Partial<CanvasNode>> = {};
	let originX = right;
	for (const batch of batches.values()) {
		const members = batch.filter(([, node]) => node.type !== 'group');
		// The gap between nodes is the tallest node in the batch plus two rows, the row a sequence message takes:
		// one for an arrow's label and one of clear space around it. Spacing scales with what is drawn.
		const gap = Math.max(0, ...members.map(([id]) => sizes[id]?.height ?? 0)) + 2 * SEQUENCE_ROW;
		originX += placed.length || originX > right ? gap : 0;
		const boxes: Record<string, Box> = {};

		if (members.some(([, node]) => node.layout?.sequence)) {
			let x = originX;
			const ordered = [...members].sort(
				([, a], [, b]) => (a.layout?.order ?? 0) - (b.layout?.order ?? 0)
			);
			const width = Math.max(...ordered.map(([id]) => sizes[id].width));
			for (const [id, node] of ordered) {
				// The header row, then a row per message and one to spare below the last.
				const height = SEQUENCE_ROW * ((node.layout?.messages ?? 0) + 2);
				boxes[id] = { x, y: top, width, height };
				x += width + gap;
			}
		} else {
			const direction = members[0][1].layout?.direction ?? 'TB';
			const ids = members.map(([id]) => id);
			const rank = rankNodes(ids, edges);
			const ranks: string[][] = [];
			for (const id of ids) (ranks[rank[id]] ??= []).push(id);
			const across = (id: string) => (direction === 'TB' ? sizes[id].width : sizes[id].height);
			const along = (id: string) => (direction === 'TB' ? sizes[id].height : sizes[id].width);
			const widest = Math.max(
				...ranks.map((row) => row.reduce((sum, id) => sum + across(id) + gap, -gap))
			);
			let offset = 0;
			for (const row of ranks.filter(Boolean)) {
				const rowWidth = row.reduce((sum, id) => sum + across(id) + gap, -gap);
				let cursor = (widest - rowWidth) / 2;
				const depth = Math.max(...row.map(along));
				for (const id of row) {
					const a = cursor;
					const b = offset + (depth - along(id)) / 2;
					boxes[id] = {
						x: originX + (direction === 'TB' ? a : b),
						y: top + (direction === 'TB' ? b : a),
						width: sizes[id].width,
						height: sizes[id].height
					};
					cursor += across(id) + gap;
				}
				offset += depth + gap;
			}
		}

		for (const [id, box] of Object.entries(boxes)) {
			changes[id] = { ...box, layout: undefined };
		}

		// A group wraps its members, with its title above them.
		for (const [id, node] of batch.filter(([, node]) => node.type === 'group')) {
			const inside = (node.layout?.members ?? []).map((member) => boxes[member]).filter(Boolean);
			if (!inside.length) {
				changes[id] = { x: originX, y: top, width: gap * 4, height: gap * 2, layout: undefined };
				continue;
			}
			const pad = gap / 2;
			const x = Math.min(...inside.map((b) => b.x)) - pad;
			const y = Math.min(...inside.map((b) => b.y)) - pad - gap / 2;
			changes[id] = {
				x,
				y,
				width: Math.max(...inside.map((b) => b.x + b.width)) + pad - x,
				height: Math.max(...inside.map((b) => b.y + b.height)) + pad - y,
				layout: undefined
			};
		}

		const all = Object.values(changes);
		originX = Math.max(originX, ...all.map((box) => (box.x ?? 0) + (box.width ?? 0)));
	}
	return changes;
};

// Longest path from the sources, so arrows point down the ranks; edges back up a cycle are skipped.
const rankNodes = (ids: string[], edges: Record<string, CanvasEdge>) => {
	const inBatch = new Set(ids);
	const out = new Map<string, string[]>();
	for (const edge of Object.values(edges)) {
		if (inBatch.has(edge.fromNode) && inBatch.has(edge.toNode) && edge.fromNode !== edge.toNode) {
			out.set(edge.fromNode, [...(out.get(edge.fromNode) ?? []), edge.toNode]);
		}
	}
	const rank: Record<string, number> = {};
	const state: Record<string, 'visiting' | 'done'> = {};
	const order: string[] = [];
	const visit = (id: string) => {
		if (state[id]) return;
		state[id] = 'visiting';
		for (const next of out.get(id) ?? []) if (state[next] !== 'visiting') visit(next);
		state[id] = 'done';
		order.push(id);
	};
	ids.forEach(visit);
	const back = new Set<string>();
	const position = Object.fromEntries(order.map((id, index) => [id, index]));
	for (const [from, targets] of out)
		for (const to of targets) if (position[to] > position[from]) back.add(`${from}>${to}`);
	for (const id of [...order].reverse()) {
		rank[id] ??= 0;
		for (const next of out.get(id) ?? []) {
			if (!back.has(`${id}>${next}`)) rank[next] = Math.max(rank[next] ?? 0, rank[id] + 1);
		}
	}
	return rank;
};

// Ink

export const inkPath = (points: [number, number][]) =>
	points.map(([x, y], index) => `${index ? 'L' : 'M'}${x} ${y}`).join(' ');

export const inkBounds = (points: [number, number][]) => {
	const xs = points.map(([x]) => x);
	const ys = points.map(([, y]) => y);
	return {
		x: Math.min(...xs),
		y: Math.min(...ys),
		right: Math.max(...xs),
		bottom: Math.max(...ys)
	};
};

// How far a point is from a polyline: the eraser takes strokes within their own width of it.
export const distanceToInk = (point: { x: number; y: number }, points: [number, number][]) => {
	let best = Infinity;
	for (let i = 0; i < points.length; i++) {
		const [ax, ay] = points[i];
		const [bx, by] = points[Math.min(i + 1, points.length - 1)];
		const dx = bx - ax;
		const dy = by - ay;
		const length = dx * dx + dy * dy;
		const t = length
			? Math.max(0, Math.min(1, ((point.x - ax) * dx + (point.y - ay) * dy) / length))
			: 0;
		best = Math.min(best, Math.hypot(point.x - (ax + t * dx), point.y - (ay + t * dy)));
	}
	return best;
};

export const INK_WIDTH = { pen: 2, highlighter: 14 };

// JSON Canvas (jsoncanvas.org) export and import

export const toJsonCanvas = (
	nodes: Record<string, CanvasNode>,
	edges: Record<string, CanvasEdge>,
	refHref: (node: CanvasNode) => string | undefined
) => ({
	nodes: Object.entries(nodes)
		.filter(([, node]) => !isInk(node) && node.type !== 'point' && node.x !== undefined)
		.map(([id, node]) => {
			const base = {
				id,
				x: Math.round(node.x ?? 0),
				y: Math.round(node.y ?? 0),
				width: Math.round(node.width ?? 0),
				height: Math.round(node.height ?? 0),
				...(node.color ? { color: node.color } : {})
			};
			if (node.type === 'group') return { ...base, type: 'group', label: node.label ?? '' };
			const url = node.type === 'ref' ? refHref(node) : undefined;
			if (url) return { ...base, type: 'link', url };
			return { ...base, type: 'text', text: node.text ?? '' };
		}),
	edges: Object.entries(edges)
		// JSON Canvas has no free arrow ends.
		.filter(([, edge]) =>
			[nodes[edge.fromNode], nodes[edge.toNode]].every((node) => node && node.type !== 'point')
		)
		.map(([id, edge]) => ({
			id,
			fromNode: edge.fromNode,
			toNode: edge.toNode,
			...(edge.fromSide ? { fromSide: edge.fromSide } : {}),
			...(edge.toSide ? { toSide: edge.toSide } : {}),
			...(edge.fromEnd ? { fromEnd: edge.fromEnd } : {}),
			...(edge.toEnd ? { toEnd: edge.toEnd } : {}),
			...(edge.color ? { color: edge.color } : {}),
			...(edge.label ? { label: edge.label } : {})
		}))
});

export const fromJsonCanvas = (
	file: any,
	taken: Set<string>
): { nodes: Record<string, CanvasNode>; edges: Record<string, CanvasEdge> } => {
	const ids = new Map<string, string>();
	const fresh = (id: string) => {
		let next = typeof id === 'string' && id && !taken.has(id) ? id : newId();
		while (taken.has(next)) next = newId();
		taken.add(next);
		ids.set(id, next);
		return next;
	};
	const color = (value: unknown) =>
		typeof value === 'string' && value in COLORS ? value : undefined;
	const nodes: Record<string, CanvasNode> = {};
	for (const node of Array.isArray(file?.nodes) ? file.nodes : []) {
		if (!node || typeof node.x !== 'number' || typeof node.y !== 'number') continue;
		const base = {
			x: node.x,
			y: node.y,
			width: typeof node.width === 'number' ? node.width : undefined,
			height: typeof node.height === 'number' ? node.height : undefined,
			color: color(node.color)
		};
		const id = fresh(node.id);
		if (node.type === 'group') nodes[id] = { ...base, type: 'group', label: node.label ?? '' };
		else
			nodes[id] = {
				...base,
				type: 'text',
				shape: 'rectangle',
				text: String(node.text ?? node.url ?? node.file ?? '')
			};
	}
	const edges: Record<string, CanvasEdge> = {};
	for (const edge of Array.isArray(file?.edges) ? file.edges : []) {
		const fromNode = ids.get(edge?.fromNode);
		const toNode = ids.get(edge?.toNode);
		if (!fromNode || !toNode) continue;
		edges[fresh(edge.id)] = {
			fromNode,
			toNode,
			...(['top', 'right', 'bottom', 'left'].includes(edge.fromSide)
				? { fromSide: edge.fromSide }
				: {}),
			...(['top', 'right', 'bottom', 'left'].includes(edge.toSide) ? { toSide: edge.toSide } : {}),
			...(['none', 'arrow'].includes(edge.fromEnd) ? { fromEnd: edge.fromEnd } : {}),
			...(['none', 'arrow'].includes(edge.toEnd) ? { toEnd: edge.toEnd } : {}),
			...(color(edge.color) ? { color: edge.color } : {}),
			...(typeof edge.label === 'string' && edge.label ? { label: edge.label } : {})
		};
	}
	return { nodes, edges };
};
