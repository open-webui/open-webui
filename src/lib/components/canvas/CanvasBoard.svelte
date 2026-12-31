<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, onMount, setContext, tick } from 'svelte';
	import { get, derived, writable } from 'svelte/store';
	import { toast } from 'svelte-sonner';
	import * as Y from 'yjs';
	import {
		Background,
		BackgroundVariant,
		ConnectionMode,
		SvelteFlow,
		useNodesInitialized,
		useSvelteFlow,
		type ColorMode,
		type Connection,
		type Edge,
		type Node
	} from '@xyflow/svelte';
	import '@xyflow/svelte/dist/style.css';
	// @ts-ignore file-saver ships without local typings in this repo.
	import fileSaver from 'file-saver';

	import { canUseArtifacts, config, machines, socket, theme, user } from '$lib/stores';
	import { searchArtifacts } from '$lib/apis/artifacts';
	import { deleteFileById, getFileById, getFileContentById, uploadFile } from '$lib/apis/files';
	import {
		downloadFileBlob,
		resolveMachineTarget,
		uploadToMachine,
		type FilesystemFile
	} from '$lib/apis/machines';
	import {
		getCanvasRefs,
		type Canvas,
		type CanvasEdge,
		type CanvasNode,
		type CanvasSource,
		type CanvasStroke
	} from '$lib/apis/canvases';
	import { convertHeicToJpeg, isHeicImage } from '$lib/utils';
	import { getDragData } from '$lib/utils/drop';
	import { CanvasSession, type CanvasPerson } from './session';
	import { FileLinks } from './fileLinks';
	import {
		ARTIFACT_SIZE,
		COLORS,
		INK_WIDTH,
		MAX_ZOOM,
		MIN_ZOOM,
		colorOf,
		colorValue,
		distanceToInk,
		fileIdOf,
		fileSize,
		fileUrl,
		fromJsonCanvas,
		imageUnder,
		inkNode,
		inkPath,
		inkWidth,
		isInk,
		isLive,
		layoutNodes,
		needsPlace,
		newId,
		OUTLINES,
		placedSize,
		placedStrokes,
		refitInk,
		strokeOutline,
		strokesOf,
		toFlowEdge,
		toFlowNode,
		toJsonCanvas,
		type CanvasContext,
		type Snap
	} from './elements';

	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import HomeWidgetPicker from '$lib/components/chat/Placeholder/HomeWidgetPicker.svelte';
	import FitView from '$lib/components/icons/FitView.svelte';
	import ArrowUpTray from '$lib/components/icons/ArrowUpTray.svelte';
	import Server from '$lib/components/icons/Server.svelte';
	import Document from '$lib/components/icons/Document.svelte';
	import Cube from '$lib/components/icons/Cube.svelte';
	import Minus from '$lib/components/icons/Minus.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import type { ResourceComment } from '$lib/apis/comments';
	import type { CommentsRequest } from '$lib/components/comments/CommentsPanel.svelte';
	import ArrowUturnLeft from '$lib/components/icons/ArrowUturnLeft.svelte';
	import ArrowUturnRight from '$lib/components/icons/ArrowUturnRight.svelte';
	import CanvasShapeNode from './CanvasShapeNode.svelte';
	import CanvasGroupNode from './CanvasGroupNode.svelte';
	import CanvasInkNode from './CanvasInkNode.svelte';
	import CanvasFileNode from './CanvasFileNode.svelte';
	import CanvasLiveNode from './CanvasLiveNode.svelte';
	import CanvasMachineFiles from './CanvasMachineFiles.svelte';
	import CanvasEdgeComponent from './CanvasEdge.svelte';
	import CanvasCursors from './CanvasCursors.svelte';
	import CanvasComments from './CanvasComments.svelte';
	import CanvasToolIcon from './CanvasToolIcon.svelte';
	import CanvasPointNode from './CanvasPointNode.svelte';
	import CanvasToolPicker from './CanvasToolPicker.svelte';

	const { saveAs } = fileSaver;

	export let canvas: Canvas;
	export let open: (href: string) => void;
	// Who else has the canvas open, and the list of every comment; the page shows both.
	export let people: CanvasPerson[] = [];
	export let commentsView: CommentsRequest | null = null;

	const i18n: typeof i18nType = getContext('i18n');
	const flow = useSvelteFlow();
	// Fitting the view never zooms past 100%: one small item shouldn't fill the screen.
	// Nodes are measured after they render; once they all are, place and size them.
	const nodesInitialized = useNodesInitialized();
	$: if ($nodesInitialized && synced) requestAnimationFrame(measure);
	const { viewport } = flow;

	type Tool =
		| 'select'
		| 'hand'
		| 'comment'
		| 'text'
		| 'sticky'
		| 'shape'
		| 'group'
		| 'arrow'
		| 'line'
		| 'pen'
		| 'highlighter'
		| 'eraser';

	const nodeTypes = {
		shape: CanvasShapeNode,
		group: CanvasGroupNode,
		ink: CanvasInkNode,
		file: CanvasFileNode,
		live: CanvasLiveNode,
		point: CanvasPointNode
	};
	const edgeTypes = { canvas: CanvasEdgeComponent, message: CanvasEdgeComponent };

	const nodes = writable<Node[]>([]);
	const edges = writable<Edge[]>([]);
	const onlySelected = derived(nodes, ($nodes) => {
		const selected = $nodes.filter((node) => node.selected);
		return selected.length === 1 ? selected[0].id : null;
	});
	const refs = writable({});
	const others = writable<Record<string, { name: string; color: string }[]>>({});
	const editing = writable<string | null>(null);
	const hoveredEdge = writable<string | null>(null);
	const joined = writable(new Set<string>());
	const reveals = writable<string[]>([]);

	const me = { id: $user?.id ?? '', name: $user?.name ?? '' };
	const myColor = colorOf(me.id);

	// The others' pointers.
	let cursors: Record<string, { x: number; y: number }> = {};

	let session: CanvasSession | null = null;
	let undoManager: Y.UndoManager | null = null;
	let synced = false;
	let canUndo = false;
	let canRedo = false;
	let tool: Tool = 'select';
	// The shape the shape tool places, and the last pen picked, for their toolbar buttons.
	let shape: NonNullable<CanvasNode['shape']> = 'rectangle';
	let penTool: Tool = 'pen';
	let color: string | null = null;
	let dashed = false;
	// How many times its tool's own width a pen draws.
	let widthScale = 1;
	let fileInput: HTMLInputElement;
	let showFileMenu = false;
	// The machine whose files are being looked through.
	let machineBrowsed: { id: string; name?: string } | null = null;
	let showMachineFiles = false;
	let colorInput: HTMLInputElement;
	let container: HTMLDivElement;
	let hovering = false;
	// Where the pointer is on the board, for the preview of what a click would place.
	let pointer: { x: number; y: number } | null = null;

	// Anyone who can open the canvas can comment on it.
	$: commentsEnabled = !!($config?.features?.enable_comments && $user);
	const commentResource = { resource_type: 'canvas' as const, resource_id: canvas.id };
	let comments: CanvasComments;
	export const showComment = (comment: ResourceComment) => comments.show(comment);
	let ready = false;

	let canvasNodes: Record<string, CanvasNode> = {};
	let canvasEdges: Record<string, CanvasEdge> = {};

	const stamp = () => ({ updated_by: me.id, updated_at: Date.now() });

	// Yjs holds plain JSON: no undefined values.
	const clean = <T extends object>(value: T): T =>
		Object.fromEntries(Object.entries(value).filter(([, v]) => v !== undefined)) as T;

	const transact = (fn: () => void, origin: string | null = null) => {
		session?.doc.transact(fn, origin);
	};

	const updateNode = (id: string, changes: Partial<CanvasNode>) => {
		const node = session?.nodes.get(id);
		if (!node || !ctx.canEdit) return;
		transact(() => session!.nodes.set(id, clean({ ...node, ...changes, ...stamp() })));
	};

	const updateEdge = (id: string, changes: Partial<CanvasEdge>) => {
		const edge = session?.edges.get(id);
		if (!edge || !ctx.canEdit) return;
		transact(() => session!.edges.set(id, clean({ ...edge, ...changes, ...stamp() })));
	};

	const addNode = (node: CanvasNode) => {
		const id = newId();
		transact(() => session!.nodes.set(id, clean({ ...node, ...stamp() })));
		return id;
	};

	const removeIds = (ids: string[]) => {
		transact(() => {
			for (const id of ids) {
				session!.nodes.delete(id);
				session!.edges.delete(id);
			}
			// What was drawn on an element goes with it.
			for (const [id, node] of session!.nodes.entries())
				if (node.on && !session!.nodes.has(node.on.id)) session!.nodes.delete(id);
			// Arrows go with the nodes they connect.
			for (const [edgeId, edge] of session!.edges.entries()) {
				if (!session!.nodes.has(edge.fromNode) || !session!.nodes.has(edge.toNode))
					session!.edges.delete(edgeId);
			}
			prunePoints();
		});
	};

	// A free end goes with the last arrow that used it.
	const prunePoints = () => {
		const used = new Set(
			[...session!.edges.values()].flatMap((edge) => [edge.fromNode, edge.toNode])
		);
		for (const [id, node] of session!.nodes.entries())
			if (node.type === 'point' && !used.has(id)) session!.nodes.delete(id);
	};

	const addPoint = (at: { x: number; y: number }) => {
		const id = newId();
		session!.nodes.set(id, { type: 'point', x: Math.round(at.x), y: Math.round(at.y), ...stamp() });
		return id;
	};

	// The innermost box containing a canvas point, by geometry, so groups and lifelines count too;
	// free ends and ink are not boxes.
	const boxAt: CanvasContext['boxAt'] = (at, exclude = []) => {
		let best: { id: string; area: number } | null = null;
		for (const node of flow.getNodes()) {
			if (node.type === 'point' || node.type === 'ink' || exclude.includes(node.id)) continue;
			const internal = flow.getInternalNode(node.id);
			const width = internal?.measured.width;
			const height = internal?.measured.height;
			const origin = internal?.internals.positionAbsolute;
			if (!width || !height || !origin) continue;
			const inside =
				at.x >= origin.x &&
				at.x <= origin.x + width &&
				at.y >= origin.y &&
				at.y <= origin.y + height;
			if (inside && (!best || width * height < best.area))
				best = { id: node.id, area: width * height };
		}
		return best?.id ?? null;
	};

	const snap = writable<Snap | null>(null);
	const snapAt: CanvasContext['snapAt'] = (at, exclude = []) => {
		const nodeId = boxAt(at, exclude);
		const internal = nodeId ? flow.getInternalNode(nodeId) : null;
		if (!nodeId || !internal?.measured.width || !internal.measured.height) return null;
		const { x, y } = internal.internals.positionAbsolute;
		const { width, height } = internal.measured;
		const sides = {
			top: { x: x + width / 2, y },
			right: { x: x + width, y: y + height / 2 },
			bottom: { x: x + width / 2, y: y + height },
			left: { x, y: y + height / 2 }
		};
		const [side, point] = Object.entries(sides).reduce((best, entry) =>
			Math.hypot(entry[1].x - at.x, entry[1].y - at.y) <
			Math.hypot(best[1].x - at.x, best[1].y - at.y)
				? entry
				: best
		);
		return { nodeId, side: side as Snap['side'], point };
	};

	const moveEnd: CanvasContext['moveEnd'] = (edgeId, end, to) => {
		const edge = session?.edges.get(edgeId);
		if (!edge || !ctx.canEdit) return;
		const nodeKey = end === 'from' ? 'fromNode' : 'toNode';
		const sideKey = end === 'from' ? 'fromSide' : 'toSide';
		const current = session!.nodes.get(edge[nodeKey]);
		transact(() => {
			if ('nodeId' in to) {
				session!.edges.set(
					edgeId,
					clean({ ...edge, [nodeKey]: to.nodeId, [sideKey]: to.side, route: undefined, ...stamp() })
				);
				prunePoints();
			} else if (current?.type === 'point') {
				session!.nodes.set(edge[nodeKey], {
					...current,
					x: Math.round(to.x),
					y: Math.round(to.y),
					...stamp()
				});
			} else {
				const pointId = addPoint(to);
				session!.edges.set(
					edgeId,
					clean({ ...edge, [nodeKey]: pointId, [sideKey]: undefined, route: undefined, ...stamp() })
				);
			}
		});
	};

	// An HTML node without a height of its own takes its page's, once, so people can still resize it.
	const unfittable = new Set<string>();
	const fitPage: CanvasContext['fitPage'] = (id, height) => {
		const node = session?.nodes.get(id);
		if (!node?.fit || !ctx.canEdit) return;
		if (!height) {
			unfittable.add(id);
			return;
		}
		transact(
			() => session!.nodes.set(id, clean({ ...node, height: Math.round(height), fit: undefined })),
			'layout'
		);
	};
	const pictures: CanvasContext['pictures'] = new Map();

	const ctx: CanvasContext = {
		canEdit: !!canvas.write_access,
		refs,
		onlySelected,
		others,
		editing,
		hoveredEdge,
		joined,
		removeIds,
		moveEnd,
		boxAt,
		snapAt,
		snap,
		reveals,
		revealed: (id) => reveals.update((ids) => ids.filter((other) => other !== id)),
		fitPage,
		saveFile: (...edit) => saveFile(...edit),
		isCanvasFile: (file) => isCanvasFile(file),
		pictures,
		updateNode,
		updateEdge,
		open
	};
	setContext('canvas', ctx);

	// Yjs to the flow

	let frame = 0;
	const rebuild = () => {
		if (!session) return;
		canvasNodes = session.nodes.toJSON();
		canvasEdges = session.edges.toJSON();
		const previousNodes = new Map(get(nodes).map((node) => [node.id, node]));
		const previousEdges = new Map(get(edges).map((edge) => [edge.id, edge]));
		nodes.set(
			Object.entries(canvasNodes).map(([id, node]) =>
				toFlowNode(id, node, previousNodes.get(id), ctx.canEdit)
			)
		);
		edges.set(
			Object.entries(canvasEdges)
				.map(([id, edge]) => toFlowEdge(id, edge, canvasNodes, previousEdges.get(id)))
				.filter((edge): edge is Edge => !!edge)
		);
		updateOthers();
		cancelAnimationFrame(frame);
		frame = requestAnimationFrame(() => tick().then(measure));
		canUndo = !!undoManager?.canUndo();
		canRedo = !!undoManager?.canRedo();
	};

	// Sizes the browser measured go back into the canvas, so the model knows where things are,
	// and nodes the model added without a place get one.
	const measure = () => {
		if (!session || !ctx.canEdit) return;
		const sizes: Record<string, { width: number; height: number }> = {};
		for (const [id, node] of Object.entries(canvasNodes)) {
			if (node.type === 'html' && node.width && node.height) {
				// A page waiting for a place is placed once its height is known.
				if (!node.fit || unfittable.has(id)) sizes[id] = { width: node.width, height: node.height };
				continue;
			}
			const measured = flow.getInternalNode(id)?.measured;
			if (measured?.width && measured?.height)
				sizes[id] = { width: Math.round(measured.width), height: Math.round(measured.height) };
		}

		// Arrow labels take room between the rows, so the layout measures them too, in canvas units.
		const labelSizes: Record<string, { width: number; height: number }> = {};
		const zoom = flow.getZoom();
		for (const label of container.querySelectorAll<HTMLElement>('[data-canvas-edge-label]')) {
			const { width, height } = label.getBoundingClientRect();
			labelSizes[label.dataset.canvasEdgeLabel!] = {
				width: Math.round(width / zoom),
				height: Math.round(height / zoom)
			};
		}
		const laidOut = layoutNodes(canvasNodes, canvasEdges, sizes, labelSizes);
		const placed = laidOut?.nodes;
		const refitted = Object.entries(canvasNodes).flatMap(([id, node]) => {
			const changes = node.on && refitInk(node, canvasNodes[node.on.id]);
			return changes ? [[id, changes] as const] : [];
		});
		// Boxes waiting for a place are measured a frame or more after they arrive: try again until they are,
		// or they stay hidden until something else changes the canvas.
		if (!laidOut && Object.values(canvasNodes).some(needsPlace)) {
			cancelAnimationFrame(frame);
			frame = requestAnimationFrame(measure);
		}
		const centered = [...pendingCenter].filter(([id]) => sizes[id]);
		for (const [id] of centered) pendingCenter.delete(id);
		const resized = Object.entries(canvasNodes).filter(
			([id, node]) =>
				!placed?.[id] &&
				!centered.some(([centeredId]) => centeredId === id) &&
				!node.layout &&
				node.type !== 'group' &&
				!isInk(node) &&
				// An image or a page has its size from the start; one that lost it takes what it measures.
				((node.type !== 'file' && !isLive(node)) || !node.width) &&
				node.shape !== 'lifeline' &&
				node.type !== 'point' &&
				sizes[id] &&
				// Whoever last edited a node measures it, so two screens never trade sizes back and forth.
				(node.width === undefined || node.updated_by === me.id) &&
				(node.width !== sizes[id].width || node.height !== sizes[id].height)
		);
		if (!placed && !resized.length && !centered.length && !refitted.length) return;
		transact(() => {
			for (const [id, center] of centered) {
				const node = session!.nodes.get(id);
				if (node)
					session!.nodes.set(id, {
						...node,
						...sizes[id],
						x: Math.round(center.x - sizes[id].width / 2),
						y: Math.round(center.y - sizes[id].height / 2)
					});
			}
			for (const [id, changes] of Object.entries(placed ?? {})) {
				const node = session!.nodes.get(id);
				if (node) session!.nodes.set(id, clean({ ...node, ...changes }));
			}
			for (const [id, node] of resized) session!.nodes.set(id, { ...node, ...sizes[id] });
			for (const [id, changes] of refitted)
				session!.nodes.set(id, clean({ ...canvasNodes[id], ...changes }));
			for (const [id, changes] of Object.entries(laidOut?.edges ?? {})) {
				const edge = session!.edges.get(id);
				if (edge) session!.edges.set(id, clean({ ...edge, ...changes }));
			}
		}, 'layout');
		if (placed) requestAnimationFrame(() => flow.fitView({ duration: 200, maxZoom: 1 }));
	};

	// Selection: mine goes into the canvas for the model and for others; theirs shows on the elements.

	let lastSelection = '';
	const publishSelection = () => {
		if (!session || !synced || !ctx.canEdit) return;
		const ids = [
			...get(nodes)
				.filter((node) => node.selected)
				.map((node) => node.id),
			...get(edges)
				.filter((edge) => edge.selected)
				.map((edge) => edge.id)
		];
		const key = ids.join(',');
		if (key === lastSelection) return;
		lastSelection = key;
		transact(() => {
			if (ids.length)
				session!.selection.set(me.id, { ids, at: Date.now(), name: me.name, color: myColor });
			else session!.selection.delete(me.id);
		}, 'presence');
	};

	const updateOthers = () => {
		if (!session) return;
		const byElement: Record<string, { name: string; color: string }[]> = {};
		for (const [userId, entry] of session.selection.entries()) {
			// A selection stays behind when its owner's connection drops.
			if (!people.some((person) => person.id === userId)) continue;
			for (const id of entry?.ids ?? [])
				(byElement[id] ??= []).push({ name: entry.name, color: entry.color });
		}
		others.set(byElement);
	};

	const unsubscribeNodes = nodes.subscribe(() => publishSelection());
	const unsubscribeEdges = edges.subscribe(() => publishSelection());

	// The boxes a selected arrow joins show their side dots, to start another arrow from them.
	$: joined.set(
		new Set($edges.filter((edge) => edge.selected).flatMap((edge) => [edge.source, edge.target]))
	);

	// Refs show the live state of what they point at.

	let refKey = '';
	const loadRefs = async (force = false) => {
		const key = Object.entries(canvasNodes)
			.filter(([, node]) => node.type === 'ref')
			.map(([id, node]) => `${id}:${node.ref?.type}:${node.ref?.id}`)
			.join(',');
		if (!key || (key === refKey && !force)) return;
		refKey = key;
		refs.set(await getCanvasRefs(getAccessToken(), canvas.id).catch(() => ({})));
	};
	$: if (synced && canvasNodes) loadRefs();

	// Editing from the flow

	let dragStart = new Map<string, { x: number; y: number }>();

	const onDragStart = (event: CustomEvent) => {
		dragStart = new Map(
			(event.detail.nodes as Node[]).map((node) => [node.id, { ...node.position }])
		);
	};

	const onDragStop = (event: CustomEvent) => {
		const moved = event.detail.nodes as Node[];
		transact(() => {
			for (const node of moved) {
				const canvasNode = session!.nodes.get(node.id);
				if (!canvasNode) continue;
				// Dragged along with what it marks, a drawing follows that.
				if (moved.some((other) => other.id === canvasNode.on?.id)) continue;
				const x = Math.round(node.position.x);
				const y = Math.round(node.position.y);
				const place = { ...canvasNode, x, y, ...stamp() };
				// Dragged on its own, it stays on an image it still lies on, and follows nothing else.
				if (isInk(canvasNode)) place.on = imageUnder(place, canvasNodes);
				session!.nodes.set(node.id, clean(place));

				// A group carries what was inside it.
				const start = dragStart.get(node.id);
				if (canvasNode.type !== 'group' || !start || !canvasNode.width || !canvasNode.height)
					continue;
				const dx = x - start.x;
				const dy = y - start.y;
				for (const [id, other] of session!.nodes.entries()) {
					if (id === node.id || moved.some((m) => m.id === id) || other.x === undefined) continue;
					if (other.on) continue;
					const inside =
						other.x >= start.x &&
						(other.y ?? 0) >= start.y &&
						other.x + (other.width ?? 0) <= start.x + canvasNode.width &&
						(other.y ?? 0) + (other.height ?? 0) <= start.y + canvasNode.height;
					if (inside)
						session!.nodes.set(id, {
							...other,
							x: other.x + dx,
							y: (other.y ?? 0) + dy,
							...stamp()
						});
				}
			}
		});
	};

	const onConnect = (connection: Connection) => {
		if (!ctx.canEdit || connection.source === connection.target) return;
		const id = newId();
		transact(() =>
			session!.edges.set(
				id,
				clean({
					fromNode: connection.source,
					toNode: connection.target,
					fromSide: (connection.sourceHandle ?? undefined) as CanvasEdge['fromSide'],
					toSide: (connection.targetHandle ?? undefined) as CanvasEdge['toSide'],
					color: color ?? undefined,
					dashed: dashed || undefined,
					...stamp()
				})
			)
		);
	};

	// A click places a new item centered on it; a drag places it filling the dragged box.
	const place = (at: { x: number; y: number }, box?: { width: number; height: number }) => {
		const size = box ?? placedSize(tool);
		const id: string = addNode({
			type: 'text',
			shape: tool === 'text' ? 'none' : tool === 'sticky' ? 'sticky' : shape,
			text: '',
			x: Math.round(box ? at.x : at.x - size.width / 2),
			y: Math.round(box ? at.y : at.y - size.height / 2),
			...(box ? { width: Math.round(box.width), height: Math.round(box.height) } : {}),
			color: color ?? undefined
		});
		if (!box) pendingCenter.set(id, at);
		tool = 'select';
		tick().then(() => editing.set(id));
	};

	// New items keep their click point as their center once their real size is known.
	const pendingCenter = new Map<string, { x: number; y: number }>();

	// Drawing tools take the pointer over the whole board.

	type DraftPoint = { x: number; y: number; pressure?: number };
	let draft: DraftPoint[] = [];
	let drawing = false;

	const local = (event: PointerEvent): DraftPoint => {
		const rect = container.getBoundingClientRect();
		return {
			x: event.clientX - rect.left,
			y: event.clientY - rect.top,
			// A mouse or a finger reports no real pressure.
			...(event.pointerType === 'pen' ? { pressure: Math.round(event.pressure * 100) / 100 } : {})
		};
	};

	const toStroke = (points: DraftPoint[]): CanvasStroke =>
		points.map(({ x, y, pressure }) => (pressure === undefined ? [x, y] : [x, y, pressure]));

	const toFlow = (point: { x: number; y: number }) => {
		const rect = container.getBoundingClientRect();
		return flow.screenToFlowPosition({ x: point.x + rect.left, y: point.y + rect.top });
	};

	const eraseAt = (event: PointerEvent) => {
		const at = toFlow(local(event));
		const gone: string[] = [];
		for (const [id, node] of Object.entries(canvasNodes)) {
			if (!isInk(node) || node.x === undefined || node.y === undefined) continue;
			const near = { x: at.x - node.x, y: at.y - node.y };
			const strokes = strokesOf(node);
			const kept = strokes.filter((stroke) => distanceToInk(near, stroke) > inkWidth(node));
			if (!kept.length) gone.push(id);
			else if (kept.length < strokes.length)
				updateNode(id, {
					...inkNode(placedStrokes({ ...node, strokes: kept })),
					points: undefined
				});
		}
		if (gone.length) removeIds(gone);
	};

	const onPointerDown = (event: PointerEvent) => {
		if (event.button !== 0) return;
		(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
		drawing = true;
		draft = [local(event)];
		if (tool === 'eraser') eraseAt(event);
	};

	const onPointerMove = (event: PointerEvent) => {
		if (!drawing) return;
		if (tool === 'eraser') return eraseAt(event);
		if (tool === 'comment') return;
		const point = local(event);
		// The browser groups the moves between two frames; a pen stroke keeps each of them.
		draft =
			tool === 'pen' || tool === 'highlighter'
				? [...draft, ...(event.getCoalescedEvents?.().map(local) ?? []), point]
				: [draft[0], point];
		if (tool === 'arrow' || tool === 'line') snap.set(snapAt(toFlow(point)));
	};

	const onPointerUp = () => {
		if (!drawing) return;
		drawing = false;
		const points = draft.map(toFlow);
		const ends = draft;
		const [ends0, ends1] = [draft[0], draft[draft.length - 1]];
		draft = [];
		if (tool === 'comment') {
			comments.start(points[0], boxAt(points[0]));
			tool = 'select';
			return;
		}
		if (placingTool) {
			const [a, b] = [points[0], points[points.length - 1]];
			const moved = points.length > 1 && (a.x !== b.x || a.y !== b.y);
			return moved
				? place(
						{ x: Math.min(a.x, b.x), y: Math.min(a.y, b.y) },
						{ width: Math.abs(b.x - a.x), height: Math.abs(b.y - a.y) }
					)
				: place(a);
		}
		if (tool === 'eraser') return;
		if (tool === 'pen' || tool === 'highlighter') {
			const stroke = toStroke(ends.map((point, index) => ({ ...point, ...points[index] })));
			const node: CanvasNode = {
				type: 'drawing',
				tool,
				// A tap is a dot: a stroke that stays where it began.
				...inkNode([stroke.length > 1 ? stroke : [stroke[0], stroke[0]]]),
				strokeWidth: widthScale === 1 ? undefined : INK_WIDTH[tool] * widthScale,
				color: color ?? (tool === 'highlighter' ? '3' : undefined)
			};
			addNode({ ...node, on: imageUnder(node, canvasNodes) });
			return;
		}
		if (points.length < 2) return;

		const { x, y, width, height } = inkNode([toStroke(points)]);
		if (ends0.x === ends1.x && ends0.y === ends1.y) return;

		if (tool === 'group') {
			const id = addNode({
				type: 'group',
				label: '',
				x,
				y,
				width,
				height,
				color: color ?? undefined
			});
			tool = 'select';
			tick().then(() => editing.set(id));
		} else if (tool === 'arrow' || tool === 'line') {
			// An arrow attaches to the box it starts or ends on, and is free where there is none.
			const start = boxAt(toFlow(ends0));
			const end = snapAt(toFlow(ends1));
			snap.set(null);
			transact(() => {
				const fromNode = start ?? addPoint(points[0]);
				const toNode = end?.nodeId ?? addPoint(points[points.length - 1]);
				if (fromNode === toNode) return prunePoints();
				session!.edges.set(
					newId(),
					clean({
						fromNode,
						toNode,
						toSide: end?.side,
						toEnd: tool === 'arrow' ? 'arrow' : 'none',
						dashed: dashed || undefined,
						color: color ?? undefined,
						...stamp()
					})
				);
			});
		}
	};

	// The style controls change what is selected, and what comes next.

	const selectedIds = () => [
		...get(nodes)
			.filter((node) => node.selected)
			.map((node) => node.id),
		...get(edges)
			.filter((edge) => edge.selected)
			.map((edge) => edge.id)
	];

	const applyStyle = (changes: { color?: string | undefined; dashed?: boolean | undefined }) => {
		transact(() => {
			for (const id of selectedIds()) {
				const target = session!.nodes.has(id) ? session!.nodes : session!.edges;
				const element = target.get(id);
				if (element) target.set(id, clean({ ...element, ...changes, ...stamp() }));
			}
		});
	};

	const pickWidth = (scale: number) => {
		widthScale = scale;
		transact(() => {
			for (const id of selectedIds()) {
				const node = session!.nodes.get(id);
				if (node?.type === 'drawing')
					updateNode(id, { strokeWidth: INK_WIDTH[(node as CanvasNode).tool ?? 'pen'] * scale });
			}
		});
	};

	const pickColor = (value: string) => {
		color = value;
		applyStyle({ color: value });
	};

	// Files are uploaded to the canvas, so whoever can open it can see them.

	const isImage = (file: File) => file.type.startsWith('image/') || isHeicImage(file);

	const naturalSize = async (image: Blob) => {
		const picture = new Image();
		picture.src = URL.createObjectURL(image);
		try {
			await picture.decode();
			return { width: picture.naturalWidth, height: picture.naturalHeight };
		} finally {
			URL.revokeObjectURL(picture.src);
		}
	};

	// Centered here, a step aside from what was just put in that place.
	const besideLast = (
		center: { x: number; y: number },
		size: { width: number; height: number }
	) => {
		let x = Math.round(center.x - size.width / 2);
		let y = Math.round(center.y - size.height / 2);
		const isTaken = () =>
			Object.values(canvasNodes).some(
				(node) =>
					(node.file || isLive(node)) &&
					Math.abs((node.x ?? 0) - x) < 20 &&
					Math.abs((node.y ?? 0) - y) < 20
			);
		while (isTaken()) {
			x += 40;
			y += 40;
		}
		return { x, y };
	};

	const uploadCanvasFile = (file: File, source?: CanvasSource) =>
		uploadFile(getAccessToken(), file, { canvas_id: canvas.id, source }, false);

	// An image is drawn as it is; anything else, such as an image this browser can't read, gets a preview.
	const addFile = async (
		file: File,
		at: { x: number; y: number },
		source?: CanvasSource,
		left?: number
	) => {
		const upload = isHeicImage(file) ? await convertHeicToJpeg(file) : file;
		const natural = isImage(file) ? await naturalSize(upload).catch(() => null) : null;
		const uploaded = await uploadCanvasFile(upload, source);
		const { width, height } = natural ?? fileSize(upload.name);
		// Full size, or as much as fits the view.
		const zoom = flow.getZoom();
		const scale = natural
			? Math.min(1, container.clientWidth / zoom / width, container.clientHeight / zoom / height)
			: 1;
		return addNode({
			type: 'file',
			file: uploaded.id,
			label: upload.name,
			...(natural ? {} : { name: upload.name }),
			...(source ? { source } : {}),
			...(left === undefined
				? besideLast(at, { width: width * scale, height: height * scale })
				: { x: Math.round(left), y: Math.round(at.y - (height * scale) / 2) }),
			width: Math.round(width * scale),
			height: Math.round(height * scale)
		});
	};

	const addFiles = async (
		files: (() => Promise<{ file: File; source?: CanvasSource }>)[],
		at: { x: number; y: number }
	) => {
		tool = 'select';
		let left: number | undefined;
		for (const read of files) {
			try {
				const { file, source } = await read();
				const node = session!.nodes.get(await addFile(file, at, source, left));
				// The next one goes beside it.
				if (node) left = node.x + node.width + 20;
			} catch (error) {
				toast.error(`${error}`);
			}
		}
	};

	const localFiles = (files?: FileList | null) =>
		[...(files ?? [])].map((file) => async () => ({ file }));

	// Files dragged from the Files panel are on a machine, and stay linked to it.
	type MachineFile = Pick<FilesystemFile, 'machine_id' | 'session_id' | 'path' | 'name'>;
	const machineFiles = (items: MachineFile[]) =>
		items.map((item) => async () => {
			const target = targetOf(item.machine_id, item.session_id);
			const result = target && (await downloadFileBlob(target, item.path));
			if (!result) throw $i18n.t('Could not read file.');
			return {
				file: new File([result.blob], item.name, { type: result.blob.type }),
				source: { machine: item.machine_id!, path: item.path, user: me.id }
			};
		});
	const targetOf = (machine?: string | null, chatId?: string | null) =>
		resolveMachineTarget(machine ?? null, $machines ?? [], getAccessToken(), { chatId });

	const sameBytes = (a: ArrayBuffer | null | undefined, b: ArrayBuffer) => {
		if (a?.byteLength !== b.byteLength) return false;
		const [one, other] = [new Uint8Array(a), new Uint8Array(b)];
		return one.every((byte, at) => byte === other[at]);
	};

	// Every change of a file is a new one. Of those made here, only the last is kept; the rest go once whoever was
	// still loading them has them.
	const replaced = new Set<string>();
	const replaceFile = (id: string, changes: Partial<CanvasNode>) => {
		const node: CanvasNode | undefined = session?.nodes.get(id);
		if (!node) return;
		transact(() => session!.nodes.set(id, clean({ ...node, ...changes })), 'layout');
		if (!changes.file) return;
		const old = node.file!;
		if (replaced.delete(old))
			setTimeout(() => {
				if (Object.values(canvasNodes).some(({ file }) => file === old)) return;
				deleteFileById(getAccessToken(), old).catch(() => {});
			}, 10000);
		replaced.add(changes.file);
	};

	const isCanvasFile: CanvasContext['isCanvasFile'] = async (fileId) => {
		const file = await getFileById(getAccessToken(), fileId).catch(() => null);
		return file?.meta?.data?.canvas_id === canvas.id;
	};

	// Any editor can write a source on a node, but only I can upload a file as me: that record says a link is mine.
	const verifySource = async (fileId: string, { machine, path }: CanvasSource) => {
		const file = await getFileById(getAccessToken(), fileId).catch(() => null);
		const { canvas_id, source } = file?.meta?.data ?? {};
		return (
			file?.user_id === me.id &&
			canvas_id === canvas.id &&
			source?.machine === machine &&
			source?.path === path
		);
	};

	// My linked files: copied again when they change on my machine, in the place they have here.
	const links = new FileLinks(async ({ id, source }, blob, version) => {
		const node: CanvasNode | undefined = session?.nodes.get(id);
		if (!node?.file || !(await verifySource(node.file, source))) return;
		const now: Partial<CanvasNode> = { source: { ...source, version } };
		const [before, after] = await Promise.all([
			getFileContentById(node.file).catch(() => null),
			blob.arrayBuffer()
		]);
		if (!sameBytes(before, after)) {
			const file = new File([blob], source.path.split(/[\\/]/).pop()!, { type: blob.type });
			// An image that is being written can't be read yet: the next change brings the whole of it.
			const size = node.name ? null : await naturalSize(file);
			now.file = (await uploadCanvasFile(file, source)).id;
			if (size && node.width) now.height = Math.round((node.width * size.height) / size.width);
		}
		const latest: CanvasNode | undefined = session?.nodes.get(id);
		// Unlinked, replaced or removed in the meantime.
		if (latest?.file !== node.file || latest?.source?.path !== source.path) return;
		replaceFile(id, now);
	});

	// An edit of a linked file goes to the machine as well, if it is mine and nothing changed there meanwhile.
	const writeBack = async (source: CanvasSource, file: File, before: ArrayBuffer) => {
		const target = source.user === me.id ? targetOf(source.machine) : null;
		const there = target && (await downloadFileBlob(target, source.path));
		if (!target || !there || !sameBytes(await there.blob.arrayBuffer(), before)) return false;
		const name = source.path.split(/[\\/]/).pop()!;
		const folder = source.path.slice(0, -name.length) || '/';
		return !!(await uploadToMachine(target, folder, new File([file], name, { type: file.type })));
	};

	const saveFile: CanvasContext['saveFile'] = async (id, file, before, accept) => {
		const source: CanvasSource | undefined = session?.nodes.get(id)?.source;
		if (!ctx.canEdit) return;
		const linked =
			source &&
			(await verifySource(session!.nodes.get(id).file, source)) &&
			(await writeBack(source, file, before));
		const uploaded = await uploadCanvasFile(file, linked ? source : undefined);
		// Both versions are kept: this one here, and the other where it is.
		if (source && !linked)
			toast.info($i18n.t('Saved on the canvas only. The file is no longer linked to its machine.'));
		accept(uploaded.id);
		replaceFile(id, { file: uploaded.id, ...(linked ? {} : { source: undefined }), ...stamp() });
	};
	$: if (synced && ctx.canEdit && $machines)
		links.watch(
			Object.entries(canvasNodes).flatMap(([id, { source }]) =>
				source?.user === me.id ? [{ id, source }] : []
			),
			$machines
		);

	const viewCenter = () => {
		const rect = container.getBoundingClientRect();
		return flow.screenToFlowPosition({
			x: rect.left + rect.width / 2,
			y: rect.top + rect.height / 2
		});
	};

	const undo = () => undoManager?.undo();
	const redo = () => undoManager?.redo();

	const isTyping = (target: EventTarget | null) =>
		target instanceof HTMLElement &&
		(target.isContentEditable ||
			['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) ||
			// In a preview that is being used.
			!!target.closest('.nokey'));

	const onKeydown = (event: KeyboardEvent) => {
		if (!hovering || isTyping(event.target)) return;
		const mod = event.metaKey || event.ctrlKey;
		if (mod && !ctx.canEdit) return;
		if (mod && event.key.toLowerCase() === 'z') {
			event.preventDefault();
			event.shiftKey ? redo() : undo();
		} else if (mod && event.key.toLowerCase() === 'y') {
			event.preventDefault();
			redo();
		} else if (event.key === 'Escape') {
			tool = 'select';
		} else if (!mod && !event.altKey && event.key.length === 1) {
			// One letter per tool, as in other whiteboards.
			const next = (
				{
					v: 'select',
					h: 'hand',
					c: 'comment',
					t: 'text',
					s: 'sticky',
					r: 'shape',
					a: 'arrow',
					l: 'line',
					p: 'pen',
					e: 'eraser'
				} as Record<string, Tool>
			)[event.key.toLowerCase()];
			const allowed =
				next === 'comment' ? commentsEnabled : ctx.canEdit || next === 'select' || next === 'hand';
			if (next && allowed) tool = next;
		}
	};

	let showArtifacts = false;
	const findArtifacts = async (query: string) =>
		(await searchArtifacts(getAccessToken(), { query })).items.map(({ id, title }) => ({
			id,
			name: title
		}));

	const addArtifact = (id: string) => {
		const at = besideLast(viewCenter(), ARTIFACT_SIZE);
		addNode({ type: 'ref', ref: { type: 'artifact', id }, ...at, ...ARTIFACT_SIZE });
		tool = 'select';
	};

	// Pasting a link to a task, note, chat or artifact adds it with its live state; other text becomes a note on the canvas,
	// and files go on it as they are.
	const onPaste = (event: ClipboardEvent) => {
		if (!hovering || isTyping(event.target) || !ctx.canEdit) return;
		const files = localFiles(event.clipboardData?.files);
		if (files.length) {
			event.preventDefault();
			addFiles(files, viewCenter());
			return;
		}
		const text = event.clipboardData?.getData('text/plain')?.trim();
		if (!text) return;
		event.preventDefault();
		const { x, y } = viewCenter();
		const link = text.match(/^(?:https?:\/\/[^/]+)?\/(tasks|notes|c|artifacts)\/([\w-]+)\/?$/);
		const sameSite = !text.startsWith('http') || text.startsWith(location.origin);
		if (link && sameSite && link[1] === 'artifacts') addArtifact(link[2]);
		else if (link && sameSite) {
			const type = ({ tasks: 'task', notes: 'note', c: 'chat' } as const)[
				link[1] as 'tasks' | 'notes' | 'c'
			];
			addNode({ type: 'ref', ref: { type, id: link[2] }, x: Math.round(x), y: Math.round(y) });
		} else {
			addNode({ type: 'text', shape: 'sticky', text, x: Math.round(x), y: Math.round(y) });
		}
	};

	// Export and import

	export const exportJsonCanvas = () => {
		const data = toJsonCanvas(canvasNodes, canvasEdges, (node) => {
			const href = (get(refs) as Record<string, { href?: string }>)[
				Object.entries(canvasNodes).find(([, other]) => other === node)?.[0] ?? ''
			]?.href;
			return href ? `${location.origin}${href}` : undefined;
		});
		saveAs(
			new Blob([JSON.stringify(data, null, '\t')], { type: 'application/json' }),
			`${canvas.title}.canvas`
		);
	};

	const toDataUrl = (blob: Blob) =>
		new Promise<string>((resolve, reject) => {
			const reader = new FileReader();
			reader.onload = () => resolve(reader.result as string);
			reader.onerror = () => reject(reader.error);
			reader.readAsDataURL(blob);
		});

	// The whole canvas at full size, wherever the view is, or a close look at the area some elements take up: only
	// the copy html2canvas draws from changes.
	const drawImage = async (ids?: string[]) => {
		const target = container.querySelector<HTMLElement>('.svelte-flow')!;
		// Every drawing is there in full, and every image has loaded.
		reveals.set([]);
		await tick();
		await Promise.allSettled([...target.querySelectorAll('img')].map((image) => image.decode()));
		// The live pages each draw their own.
		const pages = await Promise.all(
			[...pictures]
				.filter(([id]) => !ids?.length || ids.includes(id))
				.map(async ([id, draw]) => [id, await draw().catch(() => null)] as const)
		);
		const rects = [
			...target.querySelectorAll(
				ids?.length
					? ids
							.map((id) => CSS.escape(id))
							.map(
								(id) =>
									`.svelte-flow__node[data-id="${id}"], .svelte-flow__edge[data-id="${id}"] .svelte-flow__edge-path, [data-canvas-edge-label="${id}"]`
							)
							.join()
					: '.svelte-flow__node, .svelte-flow__edge-path, [data-canvas-edge-label]'
			)
		].map((element) => element.getBoundingClientRect());
		if (!rects.length) return null;
		const from = flow.screenToFlowPosition({
			x: Math.min(...rects.map((rect) => rect.left)),
			y: Math.min(...rects.map((rect) => rect.top))
		});
		const to = flow.screenToFlowPosition({
			x: Math.max(...rects.map((rect) => rect.right)),
			y: Math.max(...rects.map((rect) => rect.bottom))
		});
		const margin = 20;
		const x = from.x - margin;
		const y = from.y - margin;
		const width = to.x - from.x + margin * 2;
		const height = to.y - from.y + margin * 2;
		const { default: html2canvas } = await import('html2canvas-pro');
		return html2canvas(target, {
			backgroundColor: getComputedStyle(container).backgroundColor,
			// Sharp, but a large canvas is no bigger than the screen.
			scale: Math.min(
				ids?.length ? MAX_ZOOM : 2,
				(screen.width * devicePixelRatio) / width,
				(screen.height * devicePixelRatio) / height
			),
			logging: false,
			ignoreElements: (element) =>
				element.classList.contains('svelte-flow__background') ||
				element.classList.contains('canvas-comments') ||
				element.classList.contains('canvas-toolbar'),
			onclone: async (_, clone) => {
				for (const [id, picture] of pages) {
					const page = clone.querySelector(
						`.svelte-flow__node[data-id="${CSS.escape(id)}"] :is(iframe, canvas)`
					);
					if (!picture || !page) continue;
					const image = clone.ownerDocument.createElement('img');
					image.src = typeof picture === 'string' ? picture : await toDataUrl(picture);
					image.style.cssText = 'display: block; width: 100%; height: 100%;';
					await image.decode().catch(() => {});
					page.replaceWith(image);
				}
				clone.style.width = `${width}px`;
				clone.style.height = `${height}px`;
				clone.querySelector<HTMLElement>('.svelte-flow__viewport')!.style.transform =
					`translate(${-x}px, ${-y}px)`;
				// html2canvas cuts each SVG to its box, and an arrow's is neither around it nor the one that
				// holds its tip: put them all in one SVG that covers the canvas.
				const arrows = clone.querySelector<HTMLElement>('.svelte-flow__edges')!;
				const svg = arrows.querySelector('.svelte-flow__marker')!;
				svg.append(...arrows.querySelectorAll('.svelte-flow__edge'));
				svg.setAttribute('viewBox', `${x} ${y} ${width} ${height}`);
				svg.setAttribute('style', `width: ${width}px; height: ${height}px;`);
				arrows.replaceChildren(svg);
				arrows.style.left = `${x}px`;
				arrows.style.top = `${y}px`;
			}
		});
	};

	export const exportPng = async () => {
		const image = await drawImage();
		image?.toBlob((blob) => blob && saveAs(blob, `${canvas.title}.png`));
	};

	// Answers the model's request for a picture, once every box has its place.
	const onScreenshot = async (event: Event) => {
		const { ids, answer } = (event as CustomEvent).detail;
		try {
			do await new Promise(requestAnimationFrame);
			while (container && (!ready || (ctx.canEdit && Object.values(canvasNodes).some(needsPlace))));
			// Arrows follow their boxes a frame later.
			await new Promise(requestAnimationFrame);
			await tick();
			const image = await drawImage(ids);
			answer(image?.toDataURL() ?? null);
		} catch (error) {
			console.error('Could not draw the canvas', error);
			answer(null);
		}
	};

	type ImportFile = {
		id: string;
		filename: string;
		meta?: { name?: string; data?: { canvas_id?: string } };
	};
	let importFiles: ImportFile[] = [];
	let importChoice: ((confirmed: boolean) => void) | null = null;

	export const importJsonCanvas = async (file: File) => {
		try {
			const parsed = fromJsonCanvas(
				JSON.parse(await file.text()),
				new Set([...Object.keys(canvasNodes), ...Object.keys(canvasEdges)])
			);
			const fileIds = new Set(Object.values(parsed.nodes).map(({ file }) => fileIdOf(file ?? '')));
			const files: (ImportFile | null)[] = await Promise.all(
				[...fileIds].map((id) => id && getFileById(getAccessToken(), id).catch(() => null))
			);
			const storedFiles = files.filter((file) => file !== null);
			importFiles = storedFiles.filter(({ meta }) => meta?.data?.canvas_id !== canvas.id);
			if (importFiles.length) {
				const confirmed = await new Promise<boolean>((resolve) => (importChoice = resolve));
				importChoice = null;
				if (!confirmed) return;
			}
			// This canvas gets its own copy of each image and page; one that can't be read stays as its address.
			for (const node of Object.values(parsed.nodes)) {
				if (node.type !== 'file' || !node.file) continue;
				try {
					const fileId = fileIdOf(node.file);
					const stored = storedFiles.some(({ id }) => id === fileId);
					const res = await fetch(node.file, { credentials: stored ? 'include' : 'omit' });
					const blob = await res.blob();
					// Another app's canvas names files in its own folders, and for those this site answers with its own
					// page: only a file that was stored here can be more than an image.
					if (!res.ok || !(stored || blob.type.startsWith('image/')))
						throw new Error(res.statusText);
					if (blob.type.startsWith('text/html') && !node.name) node.type = 'html';
					else if (!blob.type.startsWith('image/')) node.name ??= 'file';
					const name = node.name || node.label || (node.type === 'html' ? 'page.html' : 'image');
					const copy = new File([blob], name, { type: blob.type });
					const metadata = { canvas_id: canvas.id };
					node.file = (await uploadFile(getAccessToken(), copy, metadata, false)).id;
				} catch {
					Object.assign(node, {
						type: 'text',
						shape: 'rectangle',
						text: node.file,
						file: undefined,
						label: undefined
					});
				}
			}
			transact(() => {
				for (const [id, node] of Object.entries(parsed.nodes))
					session!.nodes.set(id, clean({ ...node, ...stamp() }));
				for (const [id, edge] of Object.entries(parsed.edges))
					session!.edges.set(id, clean({ ...edge, ...stamp() }));
			});
			requestAnimationFrame(() => flow.fitView({ duration: 200, maxZoom: 1 }));
		} catch (error) {
			toast.error(`${error}`);
		}
	};

	const onFocus = () => loadRefs(true);

	onMount(() => {
		if (!$socket) return;
		session = new CanvasSession(canvas.id, $socket, me, canvas.data, () => {
			synced = true;
			rebuild();
			requestAnimationFrame(async () => {
				await flow.fitView({ maxZoom: 1 });
				ready = true;
			});
		});
		// The session is this board's own, so these end with it.
		session.people.subscribe((value) => {
			people = value;
			updateOthers();
		});
		session.cursors.subscribe((value) => (cursors = value));
		// A model's new drawings are shown being drawn, one after the other.
		const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
		session.nodes.observe((event, transaction) => {
			if (still || transaction.origin !== 'model') return;
			const drawings = [...event.changes.keys]
				.filter(([id, { action }]) => action === 'add' && event.target.get(id)?.type === 'drawing')
				.map(([id]) => id);
			reveals.update((ids) => [...ids, ...drawings]);
		});
		undoManager = new Y.UndoManager([session.nodes, session.edges]);
		session.doc.on('update', (_update, _origin, _doc, { changed }) => {
			if (!synced) return;
			// Rebuilt boxes are measured again, and until then the flow counts every one of them as inside a
			// selection: a click on empty space, which only changes who selects what, must not rebuild them.
			const maps = changed as Map<unknown, unknown>;
			if (maps.has(session!.nodes) || maps.has(session!.edges)) rebuild();
			else updateOthers();
		});
		container.addEventListener('screenshot', onScreenshot);
		window.addEventListener('keydown', onKeydown);
		window.addEventListener('paste', onPaste);
		window.addEventListener('focus', onFocus);
	});

	onDestroy(() => {
		importChoice?.(false);
		unsubscribeNodes();
		unsubscribeEdges();
		cancelAnimationFrame(frame);
		if (session && ctx.canEdit && session.synced) {
			transact(() => session!.selection.delete(me.id), 'presence');
		}
		links.close();
		undoManager?.destroy();
		session?.destroy();
		window.removeEventListener('keydown', onKeydown);
		window.removeEventListener('paste', onPaste);
		window.removeEventListener('focus', onFocus);
	});

	let colorMode: ColorMode;
	$: colorMode = $theme.includes('dark')
		? 'dark'
		: $theme === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches
			? 'dark'
			: 'light';

	$: drawingTool =
		['comment', 'pen', 'highlighter', 'arrow', 'line', 'group', 'eraser'].includes(tool) ||
		placingTool;
	$: placingTool = ['text', 'sticky', 'shape'].includes(tool);

	const buttonClass =
		'inline-flex h-7 min-w-7 shrink-0 items-center justify-center rounded-md p-1.5 transition disabled:opacity-30';
	const idleClass = 'text-base-500 hover:bg-base-100 dark:text-base-400 dark:hover:bg-base-800';
	const activeClass = 'bg-base-100 text-base-900 dark:bg-base-800 dark:text-base-0';

	$: shapeOptions = [
		{ id: 'rectangle', label: $i18n.t('Rectangle') },
		{ id: 'ellipse', label: $i18n.t('Ellipse') },
		{ id: 'pill', label: $i18n.t('Pill') },
		{ id: 'diamond', label: $i18n.t('Diamond') },
		{ id: 'hexagon', label: $i18n.t('Hexagon') },
		{ id: 'parallelogram', label: $i18n.t('Parallelogram') },
		{ id: 'cylinder', label: $i18n.t('Database') },
		{ id: 'speech', label: $i18n.t('Speech bubble') },
		{ id: 'cloud', label: $i18n.t('Cloud') },
		{ id: 'person', label: $i18n.t('Person') },
		{ id: 'group', label: $i18n.t('Group') },
		{ id: 'arrow', label: $i18n.t('Arrow') },
		{ id: 'line', label: $i18n.t('Line') }
	];
	$: penOptions = [
		{ id: 'pen', label: $i18n.t('Pen') },
		{ id: 'highlighter', label: $i18n.t('Highlighter') },
		{ id: 'eraser', label: $i18n.t('Eraser') }
	];

	const pickShape = (id: string) => {
		if (id === 'group' || id === 'arrow' || id === 'line') tool = id;
		else {
			shape = id as typeof shape;
			tool = 'shape';
		}
	};
</script>

<ConfirmDialog
	show={!!importChoice}
	title={$i18n.t('Import files?')}
	confirmLabel={$i18n.t('Import')}
	on:confirm={() => importChoice?.(true)}
	on:cancel={() => importChoice?.(false)}
>
	<div class="text-sm text-base-500">
		{$i18n.t('Everyone who can open this canvas will be able to see a copy of these files:')}
		<ul class="mt-2 max-h-60 list-disc overflow-y-auto ps-5">
			{#each importFiles as { id, filename, meta } (id)}
				<li class="break-all">
					<a href={fileUrl(id)} target="_blank" rel="noopener noreferrer" class="hover:underline"
						>{meta?.name || filename}</a
					>
				</li>
			{/each}
		</ul>
	</div>
</ConfirmDialog>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	bind:this={container}
	data-canvas-id={canvas.id}
	class="canvas-board relative size-full bg-base-0 dark:bg-base-1000"
	style="--canvas-edge: {colorMode === 'dark'
		? '#9ca3af'
		: '#6b7280'}; --canvas-selection: #3b82f6; --canvas-handle-fill: {colorMode === 'dark'
		? '#0b0b0b'
		: '#ffffff'};"
	on:pointerenter={() => (hovering = true)}
	on:pointerleave={() => {
		hovering = false;
		pointer = null;
		if (people.length) session?.moveCursor(null);
	}}
	on:dragover={(event) => {
		const types = event.dataTransfer?.types;
		if (ctx.canEdit && (types?.includes('Files') || types?.includes('application/x-machine-file')))
			event.preventDefault();
	}}
	on:drop={(event) => {
		const onMachine = getDragData(event.dataTransfer, 'application/x-machine-file');
		const files = onMachine
			? machineFiles(JSON.parse(onMachine))
			: localFiles(event.dataTransfer?.files);
		if (!ctx.canEdit || !files.length) return;
		event.preventDefault();
		event.stopPropagation();
		addFiles(files, flow.screenToFlowPosition({ x: event.clientX, y: event.clientY }));
	}}
	on:pointermove={(event) => {
		const rect = container.getBoundingClientRect();
		pointer = { x: event.clientX - rect.left, y: event.clientY - rect.top };
		if (people.length) {
			session?.moveCursor(flow.screenToFlowPosition({ x: event.clientX, y: event.clientY }));
		}
	}}
>
	{#if placingTool && pointer && !drawing}
		<!-- A click places the new item centered here, at the canvas's zoom. -->
		{@const outline = tool === 'shape' && shape in OUTLINES}
		<div
			class="pointer-events-none absolute z-10 flex items-center justify-center text-base-400 dark:text-base-500
				{outline ? '' : 'border border-dashed border-base-400 dark:border-base-600'}
				{tool === 'sticky'
				? 'rounded-md'
				: tool === 'text'
					? ''
					: tool === 'shape' && (shape === 'ellipse' || shape === 'pill')
						? 'rounded-full'
						: 'rounded-lg'}"
			style="left: {pointer.x}px; top: {pointer.y}px; transform: translate(-50%, -50%);
				width: {placedSize(tool).width * $viewport.zoom}px;
				height: {placedSize(tool).height * $viewport.zoom}px;
				{tool === 'sticky'
				? `background: ${colorValue(color ?? '3')}2e; border-color: ${colorValue(color ?? '3')};`
				: ''}"
		>
			{#if outline}
				<!-- The outline of the shape a click would place. -->
				<svg
					class="absolute inset-0 size-full overflow-visible"
					viewBox="0 0 100 100"
					preserveAspectRatio="none"
					aria-hidden="true"
				>
					<path
						d={OUTLINES[shape]}
						fill="none"
						stroke="currentColor"
						stroke-dasharray="4 4"
						vector-effect="non-scaling-stroke"
					/>
				</svg>
			{:else if tool === 'shape' && shape === 'person'}
				<CanvasToolIcon name="person" />
			{:else if tool === 'text'}
				<CanvasToolIcon name="text" />
			{/if}
		</div>
	{/if}

	{#if !synced}
		<div class="absolute inset-0 z-20 flex items-center justify-center">
			<Spinner className="size-5" />
		</div>
	{/if}

	<!-- Its own id, so its dot pattern isn't shared with a canvas open in another tab. -->
	<SvelteFlow
		id={`canvas-${canvas.id}`}
		{nodes}
		{edges}
		{nodeTypes}
		{edgeTypes}
		{colorMode}
		connectionMode={ConnectionMode.Loose}
		minZoom={MIN_ZOOM}
		maxZoom={MAX_ZOOM}
		nodesDraggable={ctx.canEdit && tool === 'select'}
		elementsSelectable={tool !== 'hand'}
		nodesConnectable={ctx.canEdit}
		deleteKey={ctx.canEdit ? ['Backspace', 'Delete'] : null}
		selectionOnDrag={tool === 'select'}
		panOnDrag={tool === 'hand' ? true : [1]}
		panOnScroll
		zoomOnDoubleClick={false}
		onconnect={onConnect}
		onconnectend={(event, state) => {
			if (!ctx.canEdit || state.toNode || !state.fromNode) return;
			const point = 'changedTouches' in event ? event.changedTouches[0] : event;
			const at = flow.screenToFlowPosition({ x: point.clientX, y: point.clientY });
			transact(() => {
				const toNode = addPoint(at);
				session!.edges.set(
					newId(),
					clean({
						fromNode: state.fromNode!.id,
						toNode,
						fromSide: (state.fromHandle?.id ?? undefined) as CanvasEdge['fromSide'],
						color: color ?? undefined,
						dashed: dashed || undefined,
						...stamp()
					})
				);
			});
		}}
		ondelete={({ nodes: deletedNodes, edges: deletedEdges }) =>
			removeIds([...deletedNodes.map((node) => node.id), ...deletedEdges.map((edge) => edge.id)])}
		on:nodedragstart={onDragStart}
		on:nodedragstop={onDragStop}
		on:edgemouseenter={(event) => hoveredEdge.set(event.detail.edge.id)}
		on:edgemouseleave={(event) => {
			const next = event.detail.event.relatedTarget;
			if (next instanceof Element && next.closest('.canvas-edge-end, .canvas-edge-bend')) return;
			if ($hoveredEdge === event.detail.edge.id) hoveredEdge.set(null);
		}}
		on:edgeclick={(event) => {
			if (ctx.canEdit && event.detail.event.detail === 2) editing.set(event.detail.edge.id);
		}}
	>
		<Background variant={BackgroundVariant.Dots} />

		{#if commentsEnabled}
			<CanvasComments
				bind:this={comments}
				bind:list={commentsView}
				resource={commentResource}
				{ready}
				onTop={tool === 'comment'}
			/>
		{/if}

		<!-- Over the board but under the toolbar, so its zoom buttons work with any tool. -->
		{#if drawingTool}
			<!-- svelte-ignore a11y_no_static_element_interactions -->
			<div
				class="absolute inset-0 z-[4] touch-none {tool === 'eraser'
					? 'cursor-cell'
					: 'cursor-crosshair'}"
				on:pointerdown={onPointerDown}
				on:pointermove={onPointerMove}
				on:pointerup={onPointerUp}
				on:pointercancel={onPointerUp}
			>
				{#if draft.length > 1}
					<svg
						class="pointer-events-none absolute inset-0 size-full text-base-800 dark:text-base-200"
					>
						{#if tool === 'shape' && (shape in OUTLINES || shape === 'ellipse' || shape === 'pill')}
							<!-- Dragging out a shape previews that shape. -->
							{@const x = Math.min(draft[0].x, draft[1].x)}
							{@const y = Math.min(draft[0].y, draft[1].y)}
							{@const w = Math.abs(draft[1].x - draft[0].x)}
							{@const h = Math.abs(draft[1].y - draft[0].y)}
							{#if shape in OUTLINES}
								<svg
									{x}
									{y}
									width={w}
									height={h}
									viewBox="0 0 100 100"
									preserveAspectRatio="none"
									overflow="visible"
								>
									<path
										d={OUTLINES[shape]}
										fill={color ? `${colorValue(color)}14` : 'none'}
										stroke={colorValue(color) ?? 'currentColor'}
										vector-effect="non-scaling-stroke"
									/>
								</svg>
							{:else}
								<rect
									{x}
									{y}
									width={w}
									height={h}
									rx={shape === 'pill' ? Math.min(w, h) / 2 : undefined}
									ry={shape === 'ellipse'
										? h / 2
										: shape === 'pill'
											? Math.min(w, h) / 2
											: undefined}
									style={shape === 'ellipse' ? `rx: ${w / 2}px;` : ''}
									fill={color ? `${colorValue(color)}14` : 'none'}
									stroke={colorValue(color) ?? 'currentColor'}
								/>
							{/if}
						{:else if tool === 'group' || placingTool}
							<rect
								x={Math.min(draft[0].x, draft[1].x)}
								y={Math.min(draft[0].y, draft[1].y)}
								width={Math.abs(draft[1].x - draft[0].x)}
								height={Math.abs(draft[1].y - draft[0].y)}
								rx="12"
								fill="none"
								stroke="currentColor"
								stroke-dasharray="4 4"
							/>
						{:else if tool === 'pen' || tool === 'highlighter'}
							<path
								d={strokeOutline(
									toStroke(draft),
									INK_WIDTH[tool] * widthScale * $viewport.zoom,
									tool
								)}
								fill={colorValue(color) ?? (tool === 'highlighter' ? COLORS['3'] : 'currentColor')}
								opacity={tool === 'highlighter' ? 0.35 : 1}
							/>
						{:else}
							<path
								d={inkPath(toStroke(draft))}
								fill="none"
								stroke={colorValue(color) ?? 'currentColor'}
								stroke-width={INK_WIDTH.pen}
								stroke-linecap="round"
								stroke-linejoin="round"
								stroke-dasharray={dashed ? '8 6' : undefined}
							/>
						{/if}
					</svg>
				{/if}
			</div>
		{/if}
	</SvelteFlow>

	<CanvasCursors {people} {cursors} />

	{#if showMachineFiles && machineBrowsed}
		<CanvasMachineFiles
			bind:show={showMachineFiles}
			machine={machineBrowsed}
			onPick={(file) => addFiles(machineFiles([file]), viewCenter())}
		/>
	{/if}

	<div
		class="canvas-toolbar absolute bottom-3 left-1/2 z-20 flex w-max max-w-[calc(100%-1.5rem)] -translate-x-1/2 items-center gap-0.5 rounded-xl border border-base-100 bg-base-0/90 p-1 backdrop-blur dark:border-base-850 dark:bg-base-950/90"
	>
		<div
			class="flex min-w-0 items-center gap-0.5 overflow-x-auto scrollbar-none"
			on:wheel={(e) => {
				if (e.deltaY !== 0) {
					e.preventDefault();
					e.currentTarget.scrollLeft += e.deltaY;
				}
			}}
		>
			{#each [{ id: 'select', label: $i18n.t('Select') }, { id: 'hand', label: $i18n.t('Hand') }, ...(commentsEnabled ? [{ id: 'comment', label: $i18n.t('Comment') }] : [])] as item (item.id)}
				<Tooltip content={item.label}>
					<button
						type="button"
						class="{buttonClass} {tool === item.id ? activeClass : idleClass}"
						aria-label={item.label}
						aria-pressed={tool === item.id}
						on:click={() => (tool = item.id as Tool)}
					>
						<CanvasToolIcon name={item.id} />
					</button>
				</Tooltip>
			{/each}

			{#if ctx.canEdit}
				<div class="mx-1 h-5 w-px shrink-0 bg-base-100 dark:bg-base-800"></div>

				{#each [{ id: 'text', label: $i18n.t('Text') }, { id: 'sticky', label: $i18n.t('Sticky note') }] as item (item.id)}
					<Tooltip content={item.label}>
						<button
							type="button"
							class="{buttonClass} {tool === item.id ? activeClass : idleClass}"
							aria-label={item.label}
							aria-pressed={tool === item.id}
							on:click={() => (tool = item.id as Tool)}
						>
							<CanvasToolIcon name={item.id} />
						</button>
					</Tooltip>
				{/each}
				<CanvasToolPicker
					options={shapeOptions}
					value={['group', 'arrow', 'line'].includes(tool) ? tool : shape}
					active={['shape', 'group', 'arrow', 'line'].includes(tool)}
					columns={4}
					label={$i18n.t('Shapes')}
					onPick={pickShape}
					{buttonClass}
					{idleClass}
					{activeClass}
				/>
				<CanvasToolPicker
					options={penOptions}
					value={penTool}
					active={tool === 'pen' || tool === 'highlighter' || tool === 'eraser'}
					label={$i18n.t('Pens')}
					onPick={(id) => (tool = penTool = id as Tool)}
					{buttonClass}
					{idleClass}
					{activeClass}
				/>

				{#if $machines?.length}
					<Dropdown bind:show={showFileMenu} side="top" align="center" sideOffset={8} closeOnSelect>
						<Tooltip content={$i18n.t('File')}>
							<button
								type="button"
								class="{buttonClass} {showFileMenu ? activeClass : idleClass}"
								aria-label={$i18n.t('File')}
							>
								<Document className="size-3.5" />
							</button>
						</Tooltip>
						<DropdownMenu slot="content" className="w-48">
							<button type="button" on:click={() => fileInput.click()}>
								<ArrowUpTray />
								{$i18n.t('Upload Files')}
							</button>
							{#each $machines as machine (machine.id)}
								<button
									type="button"
									on:click={() => {
										machineBrowsed = machine;
										showMachineFiles = true;
									}}
								>
									<Server />
									<span class="truncate" dir="auto">{machine.name || $i18n.t('Machine')}</span>
								</button>
							{/each}
						</DropdownMenu>
					</Dropdown>
				{:else}
					<Tooltip content={$i18n.t('File')}>
						<button
							type="button"
							class="{buttonClass} {idleClass}"
							aria-label={$i18n.t('File')}
							on:click={() => fileInput.click()}
						>
							<Document className="size-3.5" />
						</button>
					</Tooltip>
				{/if}
				<input
					bind:this={fileInput}
					type="file"
					multiple
					hidden
					on:change={() => {
						addFiles(localFiles(fileInput.files), viewCenter());
						fileInput.value = '';
					}}
				/>

				{#if $canUseArtifacts}
					<Dropdown
						role="dialog"
						ariaLabel={$i18n.t('Artifact')}
						bind:show={showArtifacts}
						side="top"
						align="center"
						sideOffset={8}
					>
						<Tooltip content={$i18n.t('Artifact')}>
							<button
								type="button"
								class="{buttonClass} {showArtifacts ? activeClass : idleClass}"
								aria-label={$i18n.t('Artifact')}
							>
								<Cube className="size-3.5" strokeWidth="1.5" />
							</button>
						</Tooltip>
						<DropdownMenu slot="content" className="w-60 max-w-[calc(100vw-2rem)]">
							<HomeWidgetPicker
								placeholder={$i18n.t('Search artifacts')}
								search={findArtifacts}
								onPick={(id) => {
									showArtifacts = false;
									addArtifact(id);
								}}
							/>
						</DropdownMenu>
					</Dropdown>
				{/if}

				<div class="mx-1 h-5 w-px shrink-0 bg-base-100 dark:bg-base-800"></div>

				<!-- One color button; its swatches open above it. -->
				<Dropdown side="top" align="center" sideOffset={8} closeOnSelect>
					<Tooltip content={$i18n.t('Color')}>
						<button type="button" class="{buttonClass} {idleClass}" aria-label={$i18n.t('Color')}>
							<span
								class="size-3 rounded-full {color ? '' : 'border border-base-400'}"
								style={color ? `background: ${colorValue(color)};` : ''}
							></span>
						</button>
					</Tooltip>
					<div
						slot="content"
						class="flex items-center gap-0.5 rounded-xl border border-base-100 bg-base-0 p-1 dark:border-base-850 dark:bg-base-950"
					>
						<button
							role="menuitemradio"
							aria-checked={color === null}
							type="button"
							class="{buttonClass} {color === null ? activeClass : idleClass}"
							aria-label={$i18n.t('No color')}
							on:click={() => {
								color = null;
								applyStyle({ color: undefined });
							}}
						>
							<span class="size-3 rounded-full border border-base-400"></span>
						</button>
						{#each Object.entries(COLORS) as [key, value] (key)}
							<button
								role="menuitemradio"
								aria-checked={color === key}
								type="button"
								class="{buttonClass} {color === key ? activeClass : idleClass}"
								aria-label={$i18n.t('Color')}
								on:click={() => pickColor(key)}
							>
								<span class="size-3 rounded-full" style="background: {value};"></span>
							</button>
						{/each}
						<!-- Any other color, from the browser's own picker; the menu stays open for it. -->
						<button
							role="menuitemradio"
							aria-checked={!!color && !(color in COLORS)}
							type="button"
							class="{buttonClass} {color && !(color in COLORS) ? activeClass : idleClass}"
							aria-label={$i18n.t('Custom color')}
							title={$i18n.t('Custom color')}
							on:click|stopPropagation={() => colorInput.click()}
						>
							<span
								class="size-3 rounded-full"
								style="background: conic-gradient({[
									...Object.values(COLORS),
									COLORS['1']
								].join()});"
							></span>
						</button>
						<input
							bind:this={colorInput}
							type="color"
							class="sr-only"
							tabindex="-1"
							value={colorValue(color) ?? '#000000'}
							aria-label={$i18n.t('Custom color')}
							on:click|stopPropagation
							on:change={(event) => pickColor(event.currentTarget.value)}
						/>
					</div>
				</Dropdown>

				<Dropdown side="top" align="center" sideOffset={8} closeOnSelect>
					<Tooltip content={$i18n.t('Pen width')}>
						<button
							type="button"
							class="{buttonClass} {idleClass}"
							aria-label={$i18n.t('Pen width')}
						>
							<span class="w-3.5 rounded-full bg-current" style="height: {widthScale * 2}px;"
							></span>
						</button>
					</Tooltip>
					<div
						slot="content"
						class="flex items-center gap-0.5 rounded-xl border border-base-100 bg-base-0 p-1 dark:border-base-850 dark:bg-base-950"
					>
						{#each [{ scale: 1, label: $i18n.t('Thin') }, { scale: 2, label: $i18n.t('Medium') }, { scale: 4, label: $i18n.t('Thick') }] as option (option.scale)}
							<button
								role="menuitemradio"
								aria-checked={widthScale === option.scale}
								type="button"
								class="{buttonClass} {widthScale === option.scale ? activeClass : idleClass}"
								aria-label={option.label}
								title={option.label}
								on:click={() => pickWidth(option.scale)}
							>
								<span class="w-3.5 rounded-full bg-current" style="height: {option.scale * 2}px;"
								></span>
							</button>
						{/each}
					</div>
				</Dropdown>

				<Tooltip content={$i18n.t('Dashed')}>
					<button
						type="button"
						class="{buttonClass} {dashed ? activeClass : idleClass}"
						aria-label={$i18n.t('Dashed')}
						aria-pressed={dashed}
						on:click={() => {
							dashed = !dashed;
							applyStyle({ dashed: dashed || undefined });
						}}
					>
						<svg
							class="size-3.5"
							viewBox="0 0 24 24"
							stroke="currentColor"
							stroke-width="2"
							aria-hidden="true"
						>
							<path d="M3 12h4 M10 12h4 M17 12h4" />
						</svg>
					</button>
				</Tooltip>

				<div class="mx-1 h-5 w-px shrink-0 bg-base-100 dark:bg-base-800"></div>

				<Tooltip content={$i18n.t('Undo')}>
					<button
						type="button"
						class="{buttonClass} {idleClass}"
						aria-label={$i18n.t('Undo')}
						disabled={!canUndo}
						on:click={undo}
					>
						<ArrowUturnLeft className="size-3.5" />
					</button>
				</Tooltip>
				<Tooltip content={$i18n.t('Redo')}>
					<button
						type="button"
						class="{buttonClass} {idleClass}"
						aria-label={$i18n.t('Redo')}
						disabled={!canRedo}
						on:click={redo}
					>
						<ArrowUturnRight className="size-3.5" />
					</button>
				</Tooltip>
			{/if}
		</div>

		<!-- Zoom stays in reach when the tools are wider than the canvas and scroll. -->
		<div class="mx-1 h-5 w-px shrink-0 bg-base-100 dark:bg-base-800"></div>
		<Tooltip content={$i18n.t('Zoom out')}>
			<button
				type="button"
				class="{buttonClass} {idleClass}"
				aria-label={$i18n.t('Zoom out')}
				disabled={$viewport.zoom <= MIN_ZOOM}
				on:click={() => flow.zoomOut({ duration: 150 })}
			>
				<Minus className="size-3.5" strokeWidth="1.5" />
			</button>
		</Tooltip>
		<Tooltip content={$i18n.t('Zoom in')}>
			<button
				type="button"
				class="{buttonClass} {idleClass}"
				aria-label={$i18n.t('Zoom in')}
				disabled={$viewport.zoom >= MAX_ZOOM}
				on:click={() => flow.zoomIn({ duration: 150 })}
			>
				<Plus className="size-3.5" strokeWidth="1.5" />
			</button>
		</Tooltip>
		<Tooltip content={$i18n.t('Fit to view')}>
			<button
				type="button"
				class="{buttonClass} {idleClass}"
				aria-label={$i18n.t('Fit to view')}
				on:click={() => flow.fitView({ duration: 200, maxZoom: 1 })}
			>
				<FitView className="size-3.5" strokeWidth="1.5" />
			</button>
		</Tooltip>
	</div>
</div>

<style>
	.canvas-board :global(.svelte-flow) {
		background: transparent;
	}
	.canvas-board :global(.svelte-flow__node) {
		background: transparent;
		border: none;
		padding: 0;
		border-radius: 0;
		box-shadow: none;
		width: auto;
	}
	.canvas-board :global(.canvas-handle) {
		opacity: 0;
		width: 8px;
		height: 8px;
		min-width: 0;
		min-height: 0;
		border: none;
		background: var(--canvas-selection);
		transition: opacity 0.15s;
	}
	/* Corners resize; the outline shows what is selected. */
	.canvas-board :global(.svelte-flow__resize-control.handle) {
		/* Over a live page, which would take the half of it that lies inside. */
		z-index: 1;
		width: 8px;
		height: 8px;
		border-radius: 2px;
		border: 1.5px solid var(--canvas-selection);
		background: var(--canvas-handle-fill);
	}
	/* The box a dragged arrow end would attach to, and the side it would take. */
	.canvas-board :global(.canvas-snap) {
		outline: 2px solid var(--canvas-selection);
		outline-offset: 2px;
		border-radius: 8px;
	}
	.canvas-board :global(.canvas-snap .canvas-handle) {
		opacity: 1;
	}
	.canvas-board :global(.canvas-snap-side) {
		transform: translate(-50%, -50%) scale(1.75) !important;
	}
	/* Arrow labels and end dots sit over the boxes, so an end attached to a box can be grabbed. */
	.canvas-board :global(.svelte-flow__edgelabel-renderer) {
		z-index: 5;
	}
	/* Handles and resize corners stay usable on nodes that otherwise let clicks through. */
	.canvas-board :global(.svelte-flow__resize-control),
	.canvas-board :global(.svelte-flow__handle) {
		pointer-events: all;
	}
	.canvas-board :global(.canvas-point-handle) {
		top: 50%;
		left: 50%;
		right: auto;
		bottom: auto;
		transform: translate(-50%, -50%);
		opacity: 0;
		pointer-events: none;
	}
	/* An uncolored arrow's tip takes the line's color; xyflow leaves it to the SVG default, black. */
	.canvas-board :global(.svelte-flow__arrowhead polyline:not([stroke])) {
		stroke: var(--canvas-edge);
		fill: var(--canvas-edge);
	}
	/* An arrow's ends move it to another box; the pill on its middle segment moves the bend. */
	.canvas-board :global(.canvas-edge-end) {
		border: 1.5px solid var(--canvas-selection);
		background: var(--canvas-handle-fill);
	}
	.canvas-board :global(.canvas-edge-bend) {
		border: 1.5px solid var(--canvas-handle-fill);
		background: var(--canvas-selection);
	}
	.canvas-board :global(.svelte-flow__resize-control.line) {
		border-color: var(--canvas-selection);
	}
	.canvas-board :global(.canvas-joined .canvas-handle.connectable),
	.canvas-board :global(.svelte-flow__node:hover .canvas-handle.connectable),
	.canvas-board :global(.svelte-flow__node.selected .canvas-handle.connectable),
	.canvas-board :global(.svelte-flow__handle.connectingfrom),
	.canvas-board :global(.svelte-flow__handle.connectingto) {
		opacity: 1;
	}
</style>
