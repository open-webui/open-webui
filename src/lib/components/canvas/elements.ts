import type { Edge, Node } from '@xyflow/svelte';
import { MarkerType } from '@xyflow/svelte';
import dagre, { type Point } from '@dagrejs/dagre';
import { getStroke } from 'perfect-freehand';
import { v4 as uuidv4 } from 'uuid';

import type { Readable, Writable } from 'svelte/store';

import { WEBUI_BASE_URL } from '$lib/constants';
import type { CanvasEdge, CanvasNode, CanvasRefState, CanvasStroke } from '$lib/apis/canvases';

export type Snap = {
	nodeId: string;
	side: 'top' | 'right' | 'bottom' | 'left';
	point: { x: number; y: number };
};

// What the board gives its nodes and edges.
export type CanvasContext = {
	canEdit: boolean;
	refs: Readable<Record<string, CanvasRefState>>;
	// The node that is selected, when it is the only one.
	onlySelected: Readable<string | null>;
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
	// Drawings a model just made, in the order they are being drawn; the first is under way.
	reveals: Readable<string[]>;
	revealed: (id: string) => void;
	// A page was drawn: its height, or null when it can't say.
	fitPage: (id: string, height: number | null) => void;
	// Keeps an edited file: on the canvas, and where it is linked to. `before` is what the edit began from, and
	// `accept` hears the new file's id just before the node gets it.
	saveFile: (
		id: string,
		file: File,
		before: ArrayBuffer,
		accept: (file: string) => void
	) => Promise<void>;
	// Whether a file was uploaded to this canvas, so everyone here can already read it.
	isCanvasFile: (file: string) => Promise<boolean>;
	// Pictures of the live pages, which nothing outside their sandbox can see.
	pictures: Map<string, () => Promise<Blob | string | null>>;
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

// A preset or hex color as hex; undefined for no color, or for anything a client made up.
export const colorValue = (color?: string | null): string | undefined => {
	if (!color) return undefined;
	if (Object.hasOwn(COLORS, color)) return COLORS[color];
	return /^#[0-9a-f]{6}$/i.test(color) ? color : undefined;
};

// Each person keeps one of the canvas colors, picked from their id.
export const colorOf = (userId: string): string => {
	const colors = Object.values(COLORS);
	return colors[[...userId].reduce((sum, char) => sum + char.charCodeAt(0), 0) % colors.length];
};

export const MIN_ZOOM = 0.05;
export const MAX_ZOOM = 4;

export const newId = () => uuidv4().replaceAll('-', '').slice(0, 8);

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

// Nodes people can use where they are: HTML on the canvas itself, an artifact, or the preview of a file.
export const isLive = (node: CanvasNode) =>
	node.type === 'html' || node.ref?.type === 'artifact' || (node.type === 'file' && !!node.name);

// The room a file's preview gets when nobody says. Keep in step with file_size in utils/canvases.py.
export const fileSize = (name: string) =>
	/\.(mp3|wav|ogg|oga|flac|m4a|aac|wma|opus)$/i.test(name)
		? { width: 360, height: 96 }
		: /\.(pdf|docx)$/i.test(name)
			? { width: 480, height: 620 }
			: { width: 480, height: 360 };
// Keep in step with ARTIFACT_SIZE in utils/canvases.py.
export const ARTIFACT_SIZE = { width: 640, height: 480 };

// Nodes that stand on their own place: arrows go around them, and the layout places them.
const isBox = (node: CanvasNode) => ['text', 'ref', 'file', 'html'].includes(node.type);

const center = (node: CanvasNode) => ({
	x: (node.x ?? 0) + (node.width ?? 0) / 2,
	y: (node.y ?? 0) + (node.height ?? 0) / 2
});

// Does the straight line from a to b pass through this box?
const crosses = (
	a: { x: number; y: number },
	b: { x: number; y: number },
	box: { x: number; y: number; width: number; height: number }
) => {
	// Clip the segment against the box, one axis at a time.
	let low = 0;
	let high = 1;
	for (const [start, delta, min, max] of [
		[a.x, b.x - a.x, box.x, box.x + box.width],
		[a.y, b.y - a.y, box.y, box.y + box.height]
	]) {
		if (delta === 0) {
			if (start < min || start > max) return false;
			continue;
		}
		const t1 = (min - start) / delta;
		const t2 = (max - start) / delta;
		low = Math.max(low, Math.min(t1, t2));
		high = Math.min(high, Math.max(t1, t2));
		if (low > high) return false;
	}
	return true;
};

// Without a side, an arrow leaves and enters on the sides facing each other. If another box stands in the
// way, it goes around instead: out and back in on the right for arrows that run up or down, on the bottom
// for arrows that run sideways, so a long arrow or a loop back never runs through the boxes between.
const facingSides = (
	from: CanvasNode,
	to: CanvasNode,
	nodes: Record<string, CanvasNode>
): [Side, Side] => {
	const a = center(from);
	const b = center(to);
	const dx = b.x - a.x;
	const dy = b.y - a.y;
	const sideways = Math.abs(dx) > Math.abs(dy);
	const blocked = Object.values(nodes).some(
		(node) =>
			node !== from &&
			node !== to &&
			isBox(node) &&
			node.x !== undefined &&
			node.y !== undefined &&
			node.width &&
			node.height &&
			crosses(a, b, { x: node.x, y: node.y, width: node.width, height: node.height })
	);
	if (blocked) return sideways ? ['bottom', 'bottom'] : ['right', 'right'];
	if (sideways) return dx > 0 ? ['right', 'left'] : ['left', 'right'];
	return dy > 0 ? ['bottom', 'top'] : ['top', 'bottom'];
};

// `laysOut`: this screen will place nodes waiting for a place, so it keeps them out of sight until it has.
// A screen that can't edit shows the server's placement instead.
export const toFlowNode = (id: string, node: CanvasNode, previous?: Node, laysOut = true): Node => {
	const type =
		node.type === 'group'
			? 'group'
			: node.type === 'point'
				? 'point'
				: isLive(node)
					? 'live'
					: node.type === 'file'
						? 'file'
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
				: // Not ??: a place that is no number (NaN) would spread to everything dragged with it.
					{ x: node.x || 0, y: node.y || 0 },
		data: { node },
		selected: previous?.selected ?? false,
		// Unplaced nodes are measured where they are, out of sight, until the layout places them.
		hidden: false,
		// Boxes sit above arrows: ink, groups and lifelines only take clicks on what they draw, so the
		// arrows under them stay clickable.
		style:
			(laysOut && node.layout) ||
			(type !== 'ink' && type !== 'point' && (node.x === undefined || node.y === undefined))
				? 'opacity: 0; pointer-events: none;'
				: type === 'ink' || type === 'group' || type === 'point' || node.shape === 'lifeline'
					? 'pointer-events: none;'
					: undefined,
		// The flow measures a node with a size only once: without its measurement, resizing starts from zero.
		...(sized && node.width && node.height
			? { width: Number(node.width), height: Number(node.height), measured: previous?.measured }
			: {}),
		// A point's x and y are its center.
		...(type === 'point' ? { origin: [0.5, 0.5] as [number, number] } : {}),
		// Groups sit under what they hold, and images and pages under arrows and ink; free arrow ends sit over everything,
		// to be grabbed.
		zIndex: ['group', 'file', 'live'].includes(type)
			? -1
			: type === 'ink'
				? 1
				: type === 'point'
					? 2
					: 0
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
			: facingSides(from, to, nodes);
	const color = colorValue(edge.color);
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
		data: { edge, color, route: routeHolds(edge, from, to) ? edge.route : undefined }
	};
};

const routeHolds = (edge: CanvasEdge, from: CanvasNode, to: CanvasNode) =>
	!!edge.route &&
	edge.route.points.length > 1 &&
	[...edge.route.points, edge.route.label ?? []].flat().every(Number.isFinite) &&
	routeKey(from).join() === edge.route.from.join() &&
	routeKey(to).join() === edge.route.to.join();

// Layout for nodes the model added without a place: measured sizes in, positions and arrow routes out.
// Flowcharts go through dagre, as Mermaid lays them out, with Mermaid's flowchart spacing defaults; dagre orders
// each row to cross fewer arrows and gives long arrows their own lanes. Sequence diagrams keep their rows.

type Box = { x: number; y: number; width: number; height: number };

// Mermaid's flowchart defaults (nodeSpacing, rankSpacing).
const NODE_SPACING = 50;
const RANK_SPACING = 50;

// Where a routed arrow's boxes were when it was routed: while both are still there, the route holds.
export const routeKey = (node?: CanvasNode) =>
	node ? [node.x, node.y, node.width, node.height].map((value) => Math.round(value ?? 0)) : [];

// A box waiting for a place: marked for layout, or added with no position at all.
const unplaced = (node: CanvasNode) =>
	(isBox(node) || node.type === 'group') && (node.x === undefined || node.y === undefined);
export const needsPlace = (node: CanvasNode) => !!node.layout || unplaced(node);

export const layoutNodes = (
	nodes: Record<string, CanvasNode>,
	edges: Record<string, CanvasEdge>,
	sizes: Record<string, { width: number; height: number }>,
	labelSizes: Record<string, { width: number; height: number }>
): {
	nodes: Record<string, Partial<CanvasNode>>;
	edges: Record<string, Partial<CanvasEdge>>;
} | null => {
	const pending = Object.entries(nodes)
		.filter(([, node]) => needsPlace(node))
		.map(
			([id, node]) =>
				[id, node.layout ? node : { ...node, layout: { batch: 'unplaced', direction: 'TB' } }] as [
					string,
					CanvasNode
				]
		);
	if (!pending.length) return null;
	// Wait until every node to place has been measured.
	if (pending.some(([id, node]) => node.type !== 'group' && !sizes[id])) return null;

	const placed = Object.values(nodes).filter((node) => !needsPlace(node));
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
	const edgeChanges: Record<string, Partial<CanvasEdge>> = {};
	let originX = right;
	for (const batch of batches.values()) {
		const members = batch.filter(([, node]) => node.type !== 'group');
		if (!members.length) continue;
		originX += placed.length || originX > right ? NODE_SPACING : 0;
		const boxes: Record<string, Box> = {};
		const routes: Record<string, { points: [number, number][]; label?: [number, number] }> = {};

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
				x += width + NODE_SPACING;
			}
		} else {
			const ids = new Set(members.map(([id]) => id));
			const graph = new dagre.graphlib.Graph({ multigraph: true });
			graph.setGraph({
				rankdir: members[0][1].layout?.direction ?? 'TB',
				nodesep: NODE_SPACING,
				ranksep: RANK_SPACING,
				marginx: 0,
				marginy: 0
			});
			graph.setDefaultEdgeLabel(() => ({}));
			for (const id of ids) graph.setNode(id, { ...sizes[id] });

			// New boxes joined to one already on the canvas are laid out around it and placed next to it,
			// not beside everything else: that box goes into the layout too, and stays where it is.
			const anchor = Object.values(edges)
				.flatMap((edge) =>
					ids.has(edge.fromNode) ? [edge.toNode] : ids.has(edge.toNode) ? [edge.fromNode] : []
				)
				.find((id) => {
					const node = nodes[id];
					return (
						node &&
						!ids.has(id) &&
						!needsPlace(node) &&
						isBox(node) &&
						node.x !== undefined &&
						node.y !== undefined
					);
				});
			const anchorNode = anchor ? nodes[anchor] : undefined;
			if (anchor && anchorNode)
				graph.setNode(anchor, {
					width: sizes[anchor]?.width ?? anchorNode.width ?? 0,
					height: sizes[anchor]?.height ?? anchorNode.height ?? 0
				});
			const inLayout = (id: string) => ids.has(id) || id === anchor;
			const routed = Object.entries(edges).filter(
				([, edge]) =>
					inLayout(edge.fromNode) &&
					inLayout(edge.toNode) &&
					(ids.has(edge.fromNode) || ids.has(edge.toNode)) &&
					edge.order === undefined
			);
			for (const [edgeId, edge] of routed) {
				// A label takes room between the rows, so dagre spaces the rows around it.
				graph.setEdge(
					edge.fromNode,
					edge.toNode,
					{ ...(labelSizes[edgeId] ?? { width: 0, height: 0 }), labelpos: 'c' },
					edgeId
				);
			}
			dagre.layout(graph);

			// dagre gives centers from its own origin: move the batch so the box it joins lands where that box
			// is. If that would put new boxes on top of ones already there, or it joins nothing, the batch
			// goes beside what is already placed, and arrows to the joined box get no route.
			const centers = [...ids].map((id) => graph.node(id));
			const corner = (node: { x?: number; y?: number; width: number; height: number }) => [
				(node.x ?? 0) - node.width / 2,
				(node.y ?? 0) - node.height / 2
			];
			const place = (left: number, upper: number, toX: number, toY: number) => {
				const shift = (x: number, y: number): [number, number] => [
					Math.round(x - left + toX),
					Math.round(y - upper + toY)
				];
				const placedBoxes: Record<string, Box> = {};
				for (const id of ids) {
					const [x, y] = shift(...(corner(graph.node(id)) as [number, number]));
					placedBoxes[id] = { x, y, width: sizes[id].width, height: sizes[id].height };
				}
				return { shift, placedBoxes };
			};
			const besideEverything = () =>
				place(
					Math.min(...centers.map((node) => corner(node)[0])),
					Math.min(...centers.map((node) => corner(node)[1])),
					originX,
					top
				);
			const laidAnchor = anchor ? graph.node(anchor) : undefined;
			let result =
				laidAnchor && anchorNode
					? place(...(corner(laidAnchor) as [number, number]), anchorNode.x ?? 0, anchorNode.y ?? 0)
					: besideEverything();
			const lands =
				laidAnchor &&
				!Object.values(result.placedBoxes).some((box) =>
					placed.some(
						(other) =>
							other !== anchorNode &&
							other.x !== undefined &&
							other.y !== undefined &&
							box.x < other.x + (other.width ?? 0) &&
							other.x < box.x + box.width &&
							box.y < other.y + (other.height ?? 0) &&
							other.y < box.y + box.height
					)
				);
			if (laidAnchor && !lands) result = besideEverything();
			Object.assign(boxes, result.placedBoxes);
			for (const [edgeId, edge] of routed) {
				if (!lands && !(ids.has(edge.fromNode) && ids.has(edge.toNode))) continue;
				const label = graph.edge({ v: edge.fromNode, w: edge.toNode, name: edgeId });
				routes[edgeId] = {
					points: (label.points ?? []).map((point: Point) => result.shift(point.x, point.y)),
					...(edge.label && label.x !== undefined && label.y !== undefined
						? { label: result.shift(label.x, label.y) }
						: {})
				};
			}
		}

		for (const [id, box] of Object.entries(boxes)) {
			changes[id] = { ...box, layout: undefined };
		}
		for (const [edgeId, route] of Object.entries(routes)) {
			const edge = edges[edgeId];
			edgeChanges[edgeId] = {
				route: {
					...route,
					from: routeKey({ ...nodes[edge.fromNode], ...boxes[edge.fromNode] }),
					to: routeKey({ ...nodes[edge.toNode], ...boxes[edge.toNode] })
				}
			};
		}

		// A group wraps its members, with its title above them.
		for (const [id, node] of batch.filter(([, node]) => node.type === 'group')) {
			const inside = (node.layout?.members ?? []).map((member) => boxes[member]).filter(Boolean);
			if (!inside.length) {
				changes[id] = {
					x: originX,
					y: top,
					width: NODE_SPACING * 4,
					height: NODE_SPACING * 2,
					layout: undefined
				};
				continue;
			}
			const pad = NODE_SPACING / 2;
			const x = Math.min(...inside.map((b) => b.x)) - pad;
			const y = Math.min(...inside.map((b) => b.y)) - pad - SEQUENCE_ROW / 2;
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
	return { nodes: changes, edges: edgeChanges };
};

// Ink

export const INK_WIDTH = { pen: 2, highlighter: 14 };

export const inkWidth = (node: Pick<CanvasNode, 'tool' | 'strokeWidth'>) =>
	node.strokeWidth ?? INK_WIDTH[node.tool ?? 'pen'];

export const strokesOf = (node: CanvasNode): CanvasStroke[] =>
	node.strokes ?? (node.points ? [node.points] : []);

const tenth = (value: number) => Math.round(value * 10) / 10;

const mapPoints = (
	strokes: CanvasStroke[],
	place: (x: number, y: number) => [number, number]
): CanvasStroke[] =>
	strokes.map((stroke) =>
		stroke.map(([x, y, pressure]) => {
			const at = place(x, y);
			return pressure === undefined ? at : [...at, pressure];
		})
	);

// Strokes in canvas coordinates, as a drawing's place and size and its strokes inside that.
export const inkNode = (strokes: CanvasStroke[]) => {
	const points = strokes.flat();
	const left = Math.round(points.reduce((least, [x]) => Math.min(least, x), Infinity));
	const top = Math.round(points.reduce((least, [, y]) => Math.min(least, y), Infinity));
	const right = points.reduce((most, [x]) => Math.max(most, x), -Infinity);
	const bottom = points.reduce((most, [, y]) => Math.max(most, y), -Infinity);
	return {
		x: left,
		y: top,
		width: Math.max(1, Math.round(right - left)),
		height: Math.max(1, Math.round(bottom - top)),
		strokes: mapPoints(strokes, (x, y) => [tenth(x - left), tenth(y - top)])
	};
};

// A drawing's strokes in canvas coordinates, the other way around.
export const placedStrokes = (node: CanvasNode) =>
	mapPoints(strokesOf(node), (x, y) => [x + (node.x ?? 0), y + (node.y ?? 0)]);

export const scaleStrokes = (strokes: CanvasStroke[], across: number, down: number) =>
	mapPoints(strokes, (x, y) => [tenth(x * across), tenth(y * down)]);

const boxOf = (node: CanvasNode) =>
	[node.x ?? 0, node.y ?? 0, node.width ?? 0, node.height ?? 0].map(Math.round);

// Where a drawing goes when the element it marks has moved or changed size; null when it is in place.
// Keep in step with refit_ink in utils/canvases.py.
export const refitInk = (node: CanvasNode, target?: CanvasNode): Partial<CanvasNode> | null => {
	if (!node.on || !target?.width || !target.height || target.x === undefined) return null;
	const box = boxOf(target);
	const [oldX, oldY, oldWidth, oldHeight] = node.on.box;
	if (box.join() === node.on.box.join() || !oldWidth || !oldHeight) return null;
	const across = box[2] / oldWidth;
	const down = box[3] / oldHeight;
	return {
		x: Math.round(box[0] + ((node.x ?? 0) - oldX) * across),
		y: Math.round(box[1] + ((node.y ?? 0) - oldY) * down),
		width: Math.max(1, Math.round((node.width ?? 1) * across)),
		height: Math.max(1, Math.round((node.height ?? 1) * down)),
		strokes: scaleStrokes(strokesOf(node), across, down),
		points: undefined,
		on: { id: node.on.id, box }
	};
};

// The topmost image or page a drawing lies on, for it to follow.
export const imageUnder = (
	ink: CanvasNode,
	nodes: Record<string, CanvasNode>
): CanvasNode['on'] => {
	const [x, y, width, height] = boxOf(ink);
	const image = Object.entries(nodes).findLast(([, node]) => {
		const [left, top, across, down] = boxOf(node);
		return (
			(node.type === 'file' || isLive(node)) &&
			x >= left &&
			y >= top &&
			x + width <= left + across &&
			y + height <= top + down
		);
	});
	return image && { id: image[0], box: boxOf(image[1]) };
};

export const inkPath = (points: CanvasStroke) =>
	points.map(([x, y], index) => `${index ? 'L' : 'M'}${x} ${y}`).join(' ');

// A stroke's outline, to fill: thinner where the pen moves fast or presses lightly. A highlighter keeps its width.
export const strokeOutline = (stroke: CanvasStroke, width: number, tool?: CanvasNode['tool']) => {
	const outline = getStroke(stroke, {
		size: width,
		simulatePressure: stroke.every(([, , pressure]) => pressure === undefined),
		...(tool === 'highlighter' ? { thinning: 0 } : {}),
		last: true
	});
	if (!outline.length) return '';
	// Curves through the middle of each side, with the corners as their control points.
	const middle = (index: number) => {
		const [ax, ay] = outline[index % outline.length];
		const [bx, by] = outline[(index + 1) % outline.length];
		return `${tenth((ax + bx) / 2)} ${tenth((ay + by) / 2)}`;
	};
	return `M${middle(0)} ${outline
		.map((_, index) => {
			const [x, y] = outline[(index + 1) % outline.length];
			return `Q${tenth(x)} ${tenth(y)} ${middle(index + 1)}`;
		})
		.join(' ')} Z`;
};

// How far a point is from a polyline: the eraser takes strokes within their own width of it.
export const distanceToInk = (point: { x: number; y: number }, points: CanvasStroke) => {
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

// JSON Canvas (jsoncanvas.org) export and import

export const fileUrl = (id?: string) =>
	new URL(`${WEBUI_BASE_URL}/api/v1/files/${encodeURIComponent(id ?? '')}/content`, location.origin)
		.href;

// The id in a stored file's address, or null for any other address.
export const fileIdOf = (address: string) => {
	const id = address.match(/\/([a-f0-9-]{36})\/content$/i)?.[1];
	const url = fileUrl(id);
	return id && (address === url || address === new URL(url).pathname) ? id : null;
};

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
			if (node.type === 'file' || node.type === 'html')
				return {
					...base,
					type: 'file',
					file: fileUrl(node.file),
					...(node.name ? { name: node.name } : {})
				};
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
		typeof value === 'string' && colorValue(value) ? value : undefined;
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
		else if (node.type === 'file' && node.file)
			// Still the address in the file: the canvas it is added to makes its own copy.
			nodes[id] = {
				...base,
				type: 'file',
				file: String(node.file),
				name: typeof node.name === 'string' ? node.name : undefined
			};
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
